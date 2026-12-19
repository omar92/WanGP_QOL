import asyncio
import base64
import io
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from PIL import Image

from plugins.studio.api import create_app
from plugins.studio.service import StudioService
from shared.utils.loras_mutipliers import parse_loras_multipliers
from shared.utils.setting_names import settings_error


class LipReadTests(TestCase):
    def test_lip_reading_selection_and_discontinuities(self):
        import numpy as np
        from plugins.studio.lipread_tracking import selected_track, transform_box

        for display in ([960, 416], [416, 960]):
            box = [.3, .2, .4, .6]
            np.testing.assert_allclose(transform_box(transform_box(box, display), display, True), box)
        frames = np.zeros((7, 64, 64, 3), dtype=np.uint8)
        left = np.array([[64., 64.], [192., 192.]])
        right = left + [300, 0]
        spec = dict(display=[640, 640], start_ms=1000, speaker=dict(at_ms=1120, box=[.1, .1, .2, .2]))
        faces = [[left, right], [right, left], [right, left], [left, right], [left, right], [left], [left]]
        self.assertTrue(all(face is left for face in selected_track(frames, faces, spec)))
        frames[0] = 255
        with self.assertRaisesRegex(ValueError, "Scene change"):
            selected_track(frames, faces, spec)
        frames[0] = 0
        with self.assertRaisesRegex(ValueError, "Speaker lost"):
            selected_track(frames, faces[:4]+[[right]]*3, spec)
        with self.assertRaisesRegex(ValueError, "overlap"):
            selected_track(frames, faces[:4]+[[left, left+1]]*3, spec)

    def test_lip_reading_dedupes_mediapipe_same_face_ghosts(self):
        import numpy as np
        from plugins.studio.lipread_tracking import dedupe_faces, selected_track

        tight = np.array([[403.0, 230.0], [464.0, 302.0]])
        ghost = np.array([[382.0, 210.0], [473.0, 305.0]])  # Larger enclosing ghost around tight (IoU ~0.51, contain=1.0)
        other = np.array([[130.0, 238.0], [191.0, 306.0]])
        overlap_a = np.array([[380.0, 230.0], [441.0, 302.0]])  # Equidistant -23px from tight (IoU with overlap_b ~0.14 < 0.35)
        overlap_b = np.array([[426.0, 230.0], [487.0, 302.0]])  # Equidistant +23px from tight

        deduped = dedupe_faces([ghost, tight, other])
        self.assertEqual({id(f) for f in deduped}, {id(tight), id(other)})

        kept_overlap = dedupe_faces([overlap_a, overlap_b])
        self.assertEqual(len(kept_overlap), 2)

        frames = np.zeros((4, 64, 64, 3), dtype=np.uint8)
        spec = dict(display=[640, 640], start_ms=0, speaker=dict(at_ms=0, box=[403/640, 230/640, 61/640, 72/640]))
        per_frame = [dedupe_faces([tight, other]), dedupe_faces([ghost, tight, other]), dedupe_faces([tight]), dedupe_faces([tight, other])]
        track = selected_track(frames, per_frame, spec)
        self.assertTrue(all(f is tight for f in track))

        # Genuine distinct overlapping speakers still raise Faces overlap.
        with self.assertRaisesRegex(ValueError, "Faces overlap"):
            selected_track(frames, [[tight], dedupe_faces([overlap_a, overlap_b]), [tight], [tight]], spec)

    @patch("plugins.studio.lipread_jobs.readiness", return_value={"ready": True})
    @patch("plugins.studio.lipread_jobs.worker")
    def test_lip_reading_api(self, worker, status):
        from threading import Event
        import time
        from plugins.studio.service import StudioService

        with TemporaryDirectory() as folder, patch("plugins.studio.service.inspect_video",
                return_value=dict(video={"duration": "20"}, display_size=[1280, 720])):
            service = StudioService(session_override=Mock(), outputs_dir_override=folder)
            clip = Path(folder) / "scene.mp4"
            clip.write_bytes(b"example")
            client = TestClient(create_app(service))
            url = "/api/video/lipread"
            src = dict(path=clip.name, revision=str(clip.stat().st_mtime_ns))
            speaker = dict(at_ms=1500, box=[.1, .2, .4, .5])
            spec = dict(src, start_ms=1000, end_ms=3000, speaker=speaker)
            for change in [dict(start_ms=-1), dict(end_ms=1100), dict(end_ms=602000),
                           dict(start_ms=19000,end_ms=20100,speaker=None), dict(revision="0"),
                           dict(path=str(clip)), dict(path="../scene.mp4"), dict(path="https://example.com"),
                           dict(speaker=dict(speaker, at_ms=3000)), dict(speaker=dict(speaker, box=[.8,0,.5,1])),
                           dict(speaker=dict(speaker, box=[0,0,1])), dict(start_ms=1.5)]:
                self.assertIn(client.post(url,json={**spec, **change}).status_code, (400,403,404,422))
            status.return_value = {"ready": False}
            self.assertEqual(client.post(url,json=spec).status_code, 400)
            worker.assert_not_called()
            status.return_value = {"ready": True}
            entered, release = Event(), Event()

            def block(payload, update, cancel):
                update(dict(stage="Tracking face"))
                entered.set()
                release.wait(3)
                return {"result": {"estimated_transcript": "ignored"}}

            worker.side_effect = block
            jid = client.post(url, json=spec).json()["id"]
            self.assertTrue(entered.wait(2))
            self.assertEqual(worker.call_args.args[0]["speaker"], speaker)
            self.assertEqual(client.post(url,json=spec).status_code, 400)
            job = url + "/" + jid
            self.assertEqual(client.get(job).json()["stage"], "Tracking face")
            self.assertEqual(client.post(job+"/cancel").json()["status"], "cancelling")
            release.set()
            for _ in range(100):
                if service.lip_jobs.active is None:
                    break
                time.sleep(.01)
            record = client.get(job).json()
            self.assertEqual(record["status"], "cancelled")
            self.assertNotIn("result", record)
            self.assertEqual(client.get(url+"/missing").status_code, 404)
            self.assertEqual(clip.read_bytes(), b"example")

    def test_transient_duplicate_face_does_not_abort_clip(self):
        from plugins.studio.lipread import single_faces

        one, two = ["speaker"], ["speaker", "duplicate"]
        self.assertEqual(list(single_faces([one, two, one, two, two, one])),
                         ["speaker", None, "speaker", None, None, "speaker"])
        with self.assertRaisesRegex(ValueError, "Multiple faces detected near 3.92s"):
            list(single_faces([one] * 98 + [two] * 3))

    def test_ignore_static_mouth_and_one_outlier(self):
        from plugins.studio.lipread import check_motion

        with self.assertRaisesRegex(ValueError, "mouth movement"):
            check_motion([0.01] * 49 + [0.35])
        check_motion([0.01, 0.12, 0.25] * 10)

    def test_visual_only_and_duration_guard(self):
        from plugins.studio.lipread import video_command

        path = Path("sample with audio.mp4")
        command = video_command(path)
        self.assertIn(str(path.resolve()), command)
        self.assertIn("-an", command)
        self.assertEqual(command[command.index("-map") + 1], "0:v:0")
        self.assertIn("fps=25", command[command.index("-vf") + 1])
        self.assertEqual(command[command.index("-frames:v") + 1], "401")

    def test_reject_invalid_checkpoint(self):
        from plugins.studio.lipread import verify

        with TemporaryDirectory() as folder:
            path = Path(folder) / "english.pth"
            path.write_bytes(b"quota exceeded")
            with self.assertRaisesRegex(ValueError, "checksum"):
                verify(path)

    def test_lip_reading_worker_boundary(self):
        import sys
        import time
        from threading import Event
        from plugins.studio import lipread_jobs

        with TemporaryDirectory() as folder:
            script = Path(folder) / "fake_worker.py"
            script.write_text(
                "import json, sys, time\n"
                "spec = json.load(sys.stdin)\n"
                "mode = spec.get('mode')\n"
                "print('noisy library log line', flush=True)\n"
                "if mode == 'ok':\n"
                "    print(json.dumps({'stage': 'Tracking face'}), flush=True)\n"
                "    print(json.dumps({'stage': 'Loading Auto-AVSR', 'mouth': 'ZmFrZQ=='}), flush=True)\n"
                "    print(json.dumps({'result': {'estimated_transcript': 'HELLO', 'start_ms': 0, 'end_ms': 1000}}), flush=True)\n"
                "elif mode == 'err':\n"
                "    print(json.dumps({'error': 'Boom inside worker'}), flush=True)\n"
                "elif mode == 'sleep':\n"
                "    print(json.dumps({'stage': 'Running'}), flush=True)\n"
                "    time.sleep(30)\n",
                encoding="utf8",
            )
            with patch.object(lipread_jobs, "WORKER", str(script)):
                updates = []
                res = lipread_jobs.worker({"mode": "ok"}, updates.append, {})
                self.assertEqual([u["stage"] for u in updates], ["Tracking face", "Loading Auto-AVSR"])
                self.assertEqual(updates[1]["mouth"], "ZmFrZQ==")
                self.assertEqual(res["result"]["estimated_transcript"], "HELLO")

                with self.assertRaisesRegex(ValueError, "Boom inside worker"):
                    lipread_jobs.worker({"mode": "err"}, lambda _: None, {})

                cancel = {}
                started = Event()
                errors = []

                def on_update(evt):
                    if evt.get("stage") == "Running":
                        started.set()

                def run_sleep():
                    try:
                        lipread_jobs.worker({"mode": "sleep"}, on_update, cancel)
                    except Exception as exc:
                        errors.append(exc)

                import threading
                t = threading.Thread(target=run_sleep, daemon=True)
                t.start()
                self.assertTrue(started.wait(5))
                cancel["stop"] = True
                proc = cancel.get("process")
                self.assertIsNotNone(proc)
                lipread_jobs.stop_process(proc)
                t.join(timeout=5)
                self.assertFalse(t.is_alive())
                self.assertTrue(errors)

    @patch("plugins.studio.lipread_jobs.readiness", return_value={"ready": True})
    @patch("plugins.studio.lipread_jobs.worker")
    def test_lip_reading_upload_and_generation_guard(self, worker, status):
        from plugins.studio.service import StudioService

        with TemporaryDirectory() as folder, patch("plugins.studio.service.inspect_video",
                return_value=dict(video={"duration": "5"}, display_size=[640, 480])):
            service = StudioService(session_override=Mock(), outputs_dir_override=folder)
            upload_dir = service.uploads_dir()
            vid = upload_dir / "clip.mp4"
            vid.write_bytes(b"mp4")
            nested = upload_dir / "sub" / "clip.mp4"
            nested.parent.mkdir(parents=True, exist_ok=True)
            nested.write_bytes(b"mp4")
            img = upload_dir / "pic.png"
            img.write_bytes(b"png")

            resolved, size, duration = service.lip_source(f"studio_uploads/{vid.name}", str(vid.stat().st_mtime_ns))
            self.assertEqual(resolved, vid.resolve())
            self.assertEqual(size, [640, 480])
            self.assertEqual(duration, 5000)

            with self.assertRaises(PermissionError):
                service.lip_source("studio_uploads/sub/clip.mp4", str(nested.stat().st_mtime_ns))
            with self.assertRaises(PermissionError):
                service.lip_source(f"studio_uploads/{img.name}", str(img.stat().st_mtime_ns))

            client = TestClient(create_app(service))
            with patch.object(service, "list_jobs", return_value=[{"status": "running"}]):
                resp = client.post("/api/video/lipread", json={
                    "path": f"studio_uploads/{vid.name}",
                    "revision": str(vid.stat().st_mtime_ns),
                    "start_ms": 0,
                    "end_ms": 2000,
                })
                self.assertEqual(resp.status_code, 400)
                self.assertIn("generation", resp.json()["detail"].lower())
                worker.assert_not_called()

    @patch("plugins.studio.lipread_jobs.readiness")
    @patch("plugins.studio.lipread_jobs.worker")
    def test_lip_reading_audio_modes_probe_setup_and_alternatives(self, worker, readiness):
        import time
        import numpy as np
        from plugins.studio.lipread import audio_command
        from plugins.studio.lipread_tracking import run as run_worker
        from plugins.studio.service import StudioService

        cmd = audio_command(Path("clip.mp4"), {"start_ms": 1000, "end_ms": 3500})
        self.assertIn("-vn", cmd)
        self.assertEqual(cmd[cmd.index("-ac") + 1], "1")
        self.assertEqual(cmd[cmd.index("-ar") + 1], "16000")
        self.assertEqual(cmd[cmd.index("-f") + 1], "f32le")
        self.assertEqual(cmd[cmd.index("-ss") + 1], "1.0")
        self.assertEqual(cmd[cmd.index("-t") + 1], "2.5")

        readiness.return_value = {
            "ready": True,
            "modes": {
                "lip": {"label": "Lip motion only", "ready": True, "missing": [], "download_bytes": 0},
                "audio": {"label": "Audio only", "ready": False, "missing": ["Whisper processor"], "download_bytes": 3500000},
                "audiovisual": {"label": "Audio with face tracking", "ready": False, "missing": ["Whisper processor"], "download_bytes": 3500000},
            },
        }
        with TemporaryDirectory() as folder, patch("plugins.studio.service.inspect_video") as inspect_mock:
            service = StudioService(session_override=Mock(), outputs_dir_override=folder)
            clip = Path(folder) / "av.mp4"
            clip.write_bytes(b"av")
            client = TestClient(create_app(service))
            src = {"path": clip.name, "revision": str(clip.stat().st_mtime_ns)}

            inspect_mock.return_value = {"video": {"duration": "8"}, "audio": [], "display_size": [640, 480]}
            probe = client.post("/api/video/lipread/probe", json=src)
            self.assertEqual(probe.status_code, 200)
            self.assertFalse(probe.json()["has_audio"])
            self.assertEqual(client.post("/api/video/lipread", json={**src, "start_ms": 0, "end_ms": 2000, "mode": "audio"}).status_code, 400)

            inspect_mock.return_value = {"video": {"duration": "8"}, "audio": [{"codec_type": "audio"}], "display_size": [640, 480]}
            probe = client.post("/api/video/lipread/probe", json=src)
            self.assertTrue(probe.json()["has_audio"])
            self.assertEqual(client.post("/api/video/lipread", json={**src, "start_ms": 0, "end_ms": 2000, "mode": "audio", "language": "xx"}).status_code, 422)
            self.assertEqual(client.post("/api/video/lipread", json={**src, "start_ms": 0, "end_ms": 2000, "mode": "audio", "language": "ar"}).status_code, 400)
            worker.assert_not_called()

            self.assertEqual(client.post("/api/video/lipread/setup", json={"target": "bad"}).status_code, 422)
            def install(*args):
                readiness.return_value["modes"]["audio"]["ready"] = True
                return {"result": {"setup_target": "audio", "ready": True}}

            worker.side_effect = install
            setup_res = client.post("/api/video/lipread/setup", json={"target": "audio"})
            self.assertEqual(setup_res.status_code, 200)
            jid = setup_res.json()["id"]
            for _ in range(100):
                if service.lip_jobs.active is None:
                    break
                time.sleep(0.01)
            self.assertEqual(client.get(f"/api/video/lipread/{jid}").json()["status"], "completed")
            self.assertEqual(client.get(f"/api/video/lipread/{jid}").json()["setup_target"], "audio")
            self.assertEqual(worker.call_args.args[0], {"setup_target": "audio"})

            events = []
            with patch("plugins.studio.lipread_tracking.emit", side_effect=lambda **kw: events.append(kw)):
                fake_crops = np.zeros((30, 88, 88, 3), dtype=np.uint8)
                run_worker(
                    clip,
                    {"mode": "audiovisual", "language": "ar", "start_ms": 0, "end_ms": 1200, "display": [640, 480], "low_motion": True, "track": []},
                    read_frames=lambda *_: None,
                    mouth_frames=lambda p, s, require_motion=True: (fake_crops, 1.0),
                    load_model=lambda *_: None,
                    decode_candidates=lambda *_: ["X"],
                    read_audio=lambda *_: np.zeros(16000, dtype=np.float32),
                    decode_whisper=lambda t, a, d, lang: ("مرحبا", ["أهلا"]),
                )
            res = events[-1]["result"]
            self.assertEqual(res["estimated_transcript"], "مرحبا")
            self.assertEqual(res["alternatives"], ["أهلا"])
            self.assertEqual(res["language"], "ar")
            self.assertIn("Low visible mouth movement", res["warnings"][0])

    def test_whisper_partial_install(self):
        from plugins.studio import lipread
        with TemporaryDirectory() as folder, patch.object(lipread, "has_local_whisper_weights", return_value=True), \
                patch.object(lipread, "WHISPER_PROC_DIR", Path(folder)):
            for name in lipread.WHISPER_PROC_FILES:
                (Path(folder)/name).write_text('{"test":1}')
            vocab = Path(folder)/"vocab.json"
            vocab.write_text('{"incomplete"')
            self.assertIn("vocab.json", str(lipread.whisper_ready()[1]))
            vocab.write_text('{"fixed":1}')
            (Path(folder)/"merges.txt").unlink()
            self.assertIn("merges.txt", str(lipread.whisper_ready()[1]))

    def test_lip_pause_and_overlap(self):
        import numpy as np
        from plugins.studio.lipread import plan_chunks
        from plugins.studio.lipread_tracking import speech_ranges, audio_activity, remove_overlap
        sound = np.ones(20*16000, dtype=np.float32)
        sound[9*16000:9*16000+6400] = 0
        spans = speech_ranges(plan_chunks(1000, 21000), audio_activity(sound))
        self.assertTrue(10100 <= spans[0][1] <= 10300)
        self.assertEqual(spans[0][3], spans[1][2])
        for duration in (16001, 30000, 32000, 600000):
            spans = speech_ranges(plan_chunks(100, duration+100), np.full(15000, 2.))
            self.assertEqual((spans[0][0], spans[-1][1]), (100, duration+100))
            self.assertTrue(all(520 <= right-left <= 16000 for _,_,left,right in spans))
            for first, second in zip(spans, spans[1:]):
                self.assertEqual(first[1], second[0])
                self.assertEqual(first[3]-second[2], 480)
        self.assertEqual(remove_overlap("in the room", "THE ROOM today"), "today")
        self.assertEqual(remove_overlap("please stop", "stop now"), "stop now")

    def test_whisper_skips_silent_tail(self):
        import numpy as np
        from plugins.studio.lipread_tracking import run
        samples = np.zeros(18 * 16000, dtype=np.float32)
        samples[:4 * 16000] = .2
        decoder = Mock(return_value=("Speech", []))
        with patch("plugins.studio.lipread_tracking.emit") as events:
            run(None, dict(start_ms=0, end_ms=18000, mode="audio"), None, None, None, None,
                read_audio=lambda *_: samples, decode_whisper=decoder)
        decoder.assert_called_once()
        result = events.call_args.kwargs["result"]
        self.assertEqual(result["estimated_transcript"], "Speech")
        self.assertEqual(len(result["cues"]), 1)
        self.assertIn("silent", result["warnings"][0])

    def test_lip_reading_chunking_and_multi_chunk_tracking(self):
        import numpy as np
        from plugins.studio.lipread import plan_chunks
        from plugins.studio.lipread_tracking import run as run_worker

        self.assertEqual(plan_chunks(0, 16000), [(0, 16000)])
        self.assertEqual(plan_chunks(0, 18000), [(0, 9000), (9000, 18000)])
        self.assertEqual(plan_chunks(0, 16300), [(0, 8150), (8150, 16300)])
        chunks_40 = plan_chunks(1000, 41000)
        self.assertEqual(len(chunks_40), 3)
        self.assertEqual(chunks_40[0][0], 1000)
        self.assertEqual(chunks_40[-1][1], 41000)
        self.assertTrue(all(520 <= b - a <= 16000 for a, b in chunks_40))

        seen_specs = []
        load_calls = [0]

        def fake_mouth(path, s, require_motion=True):
            seen_specs.append((s["start_ms"], s["end_ms"], s.get("speaker")))
            s["track"] = [[0.1, 0.1, 0.2, 0.2]] * 10
            return np.zeros((10, 88, 88, 3), dtype=np.uint8), 1.0

        def fake_load(torch, device):
            load_calls[0] += 1
            return "model", "tokens"

        words = iter([["First part", "Alt 1"], ["Second part"], ["Third part"]])
        events = []
        with patch("plugins.studio.lipread_tracking.emit", side_effect=lambda **kw: events.append(kw)):
            run_worker(
                Path("long.mp4"),
                {
                    "mode": "lip",
                    "start_ms": 0,
                    "end_ms": 36000,
                    "display": [640, 480],
                    "speaker": {"at_ms": 15000, "box": [0.3, 0.2, 0.2, 0.4]},
                },
                read_frames=lambda *_: None,
                mouth_frames=fake_mouth,
                load_model=fake_load,
                decode_candidates=lambda *_: next(words),
            )
        self.assertEqual(load_calls[0], 1)
        # Anchor chunk 1 (12000..24000) runs first, then chunk 2 forward, then chunk 0 backward.
        self.assertEqual([s[:2] for s in seen_specs], [(12000, 24000), (24000, 36000), (0, 12000)])
        self.assertEqual(seen_specs[1][2]["box"], [0.1, 0.1, 0.2, 0.2])
        self.assertEqual(seen_specs[2][2]["box"], [0.1, 0.1, 0.2, 0.2])
        res = events[-1]["result"]
        self.assertEqual(res["estimated_transcript"], "First part Second part Third part")
        self.assertEqual(len(res["cues"]), 3)

    def test_lip_reading_partial_face_coverage(self):
        import numpy as np
        from plugins.studio.lipread_tracking import InsufficientFaceCoverage, run

        def mouth(path, spec, require_motion):
            if spec["start_ms"] == 0:
                raise InsufficientFaceCoverage("No consistent face")
            spec["track"] = [[.1, .2, .3, .4]] * 216
            return np.zeros((216, 88, 88, 3), dtype=np.uint8), 1.

        spec = dict(mode="lip", start_ms=0, end_ms=17263, display=[924, 720])
        def analyze(**changes):
            run(Path("clip.mp4"), {**spec, **changes}, None, mouth,
                lambda *_: (), lambda *_: ["Second section"])

        with patch("plugins.studio.lipread_tracking.emit") as events:
            analyze()
            result = events.call_args.kwargs["result"]
            self.assertIn("Skipped 0.000–8.640", result["warnings"][0])
            self.assertEqual([(c["start_ms"], c["end_ms"]) for c in result["cues"]], [(8640, 17263)])
            self.assertEqual(len(result["cues"][0]["track"]), 216)
            self.assertIsNone(result["face_coverage"])
            with self.assertRaises(InsufficientFaceCoverage):
                analyze(speaker={"at_ms": 0, "box": [.1, .2, .3, .4]})
            with self.assertRaises(InsufficientFaceCoverage):
                analyze(end_ms=8000)

    def test_lip_reading_auto_splits_and_pauses_on_multi_face_shots(self):
        import types
        import numpy as np
        from plugins.studio import lipread
        from plugins.studio.lipread_tracking import (
            MultipleFacesDetected,
            run as run_worker,
            usable_single_face_spans,
        )

        fake_lm = np.tile([230.0, 210.0], (478, 1))
        fake_lm[61] = [200.0, 220.0]
        fake_lm[291] = [260.0, 220.0]
        fake_lm[13] = [230.0, 215.0]
        fake_lm[14] = [230.0, 230.0]
        fake_lm[33] = [210.0, 190.0]
        fake_lm[133] = [220.0, 190.0]
        fake_lm[362] = [245.0, 190.0]
        fake_lm[263] = [255.0, 190.0]
        fake_lm[98] = [225.0, 205.0]
        fake_lm[2] = [230.0, 205.0]
        fake_lm[327] = [235.0, 205.0]
        f1 = fake_lm
        f2 = fake_lm + 200.0
        # Timeline (100 frames = 4.000s starting at 1000ms):
        # 0..29 (30f): 1 face
        # 30..32 (3f = 0.12s): 2 faces -> must split!
        # 33..69 (37f): 1 face (with 1-frame glitch at 50)
        # 70..75 (6f): 0 faces -> must split!
        # 76..99 (24f): 1 face
        detections = (
            [[f1]] * 30
            + [[f1, f2]] * 3
            + [[f1]] * 17 + [[]] + [[f1]] * 19
            + [[]] * 6
            + [[f1]] * 24
        )
        spans, skipped = usable_single_face_spans(detections, 1000)
        self.assertEqual(spans, [(0, 30), (33, 70), (76, 100)])
        self.assertEqual(skipped, [
            (1000 + 30 * 40, 1000 + 33 * 40, "multiple faces"),
            (1000 + 70 * 40, 1000 + 76 * 40, "no clear face"),
        ])

        # Case 1: Audio + tracking (audiovisual) handles multi-face cut without failing; pauses tracking over bad frames.
        with patch("plugins.studio.lipread.read_frames", return_value=np.zeros((100, 640, 640, 3), dtype=np.uint8)), \
             patch("plugins.studio.lipread_tracking.detect", return_value=detections), \
             patch("plugins.studio.lipread.check_motion"), \
             patch("plugins.studio.lipread_tracking.emit") as events:
            run_worker(
                Path("podcast.mp4"),
                {"mode": "audiovisual", "start_ms": 1000, "end_ms": 5000, "display": [640, 640], "language": "en"},
                lipread.read_frames,
                lipread.mouth_frames,
                lambda *_: (),
                lambda *_: ["unused"],
                read_audio=lambda *_: np.ones(16000 * 4, dtype=np.float32) * 0.2,
                decode_whisper=lambda *args, **kw: ("Speaker one then two.", ["Alt"], None),
                load_whisper=lambda *_: "wh",
            )
            av_res = events.call_args.kwargs["result"]
            self.assertIn("Speaker one then two.", av_res["estimated_transcript"])
            self.assertTrue(any("Face tracking paused during 2.200–2.320 s (multiple faces)" in w for w in av_res["warnings"]))
            self.assertEqual(len(av_res["cues"][0]["track"]), 100)
            self.assertIsNotNone(av_res["cues"][0]["track"][10])
            self.assertIsNone(av_res["cues"][0]["track"][31])

        # Case 2: Lip motion (lip) splits around the multi-face and no-face gaps and decodes all clean segments!
        seen_crop_lens = []

        def fake_decode(_torch, _model, _tokens, crops, _dev):
            seen_crop_lens.append(len(crops))
            return [f"Seg {len(seen_crop_lens)}"]

        vp_mod = types.ModuleType("preparation.detectors.mediapipe.video_process")
        vp_mod.VideoProcess = lambda: (lambda fr, _pts: np.zeros((len(fr), 96, 96, 3), dtype=np.uint8))
        prep_mod = types.ModuleType("preparation")
        det_mod = types.ModuleType("preparation.detectors")
        mp_mod = types.ModuleType("preparation.detectors.mediapipe")
        fake_pkgs = {
            "preparation": prep_mod,
            "preparation.detectors": det_mod,
            "preparation.detectors.mediapipe": mp_mod,
            "preparation.detectors.mediapipe.video_process": vp_mod,
        }

        with patch.dict("sys.modules", fake_pkgs), \
             patch("plugins.studio.lipread.read_frames", return_value=np.zeros((100, 640, 640, 3), dtype=np.uint8)), \
             patch("plugins.studio.lipread_tracking.detect", return_value=detections), \
             patch("plugins.studio.lipread.check_motion"), \
             patch("plugins.studio.lipread_tracking.emit") as events:
            run_worker(
                Path("podcast.mp4"),
                {"mode": "lip", "start_ms": 1000, "end_ms": 5000, "display": [640, 640]},
                lipread.read_frames,
                lipread.mouth_frames,
                lambda *_: ("m", "t"),
                fake_decode,
            )
            lip_res = events.call_args.kwargs["result"]
            self.assertEqual(seen_crop_lens, [30, 37, 24])
            self.assertEqual([(c["start_ms"], c["end_ms"]) for c in lip_res["cues"]], [
                (1000, 2200),
                (2320, 3800),
                (4040, 5000),
            ])
            self.assertTrue(any("Skipped 2.200–2.320 s (multiple faces)" in w for w in lip_res["warnings"]))

        # Case 3: Pure multi-face range with no usable >=520ms single-face span still raises MultipleFacesDetected.
        all_multi = [[f1, f2]] * 40
        with patch.dict("sys.modules", fake_pkgs), \
             patch("plugins.studio.lipread.read_frames", return_value=np.zeros((40, 640, 640, 3), dtype=np.uint8)), \
             patch("plugins.studio.lipread_tracking.detect", return_value=all_multi):
            with self.assertRaises(MultipleFacesDetected):
                run_worker(
                    Path("two.mp4"),
                    {"mode": "lip", "start_ms": 0, "end_ms": 1600, "display": [640, 640]},
                    lipread.read_frames,
                    lipread.mouth_frames,
                    lambda *_: ("m", "t"),
                    fake_decode,
                )

    def test_lip_reading_selected_speaker_graceful_face_loss(self):
        import types
        import numpy as np
        from plugins.studio import lipread
        from plugins.studio.lipread_tracking import run as run_worker, selected_track

        fake_lm = np.tile([230.0, 210.0], (478, 1))
        fake_lm[61] = [200.0, 220.0]
        fake_lm[291] = [260.0, 220.0]
        fake_lm[13] = [230.0, 215.0]
        fake_lm[14] = [230.0, 230.0]
        fake_lm[33] = [210.0, 190.0]
        fake_lm[133] = [220.0, 190.0]
        fake_lm[362] = [245.0, 190.0]
        fake_lm[263] = [255.0, 190.0]
        fake_lm[98] = [225.0, 205.0]
        fake_lm[2] = [230.0, 205.0]
        fake_lm[327] = [235.0, 205.0]
        other_lm = fake_lm + 200.0

        # Direct selected_track(..., stop_on_loss=False): recovers missing anchor frame +1 and stops on speaker loss.
        frames_loss = np.zeros((60, 640, 640, 3), dtype=np.uint8)
        dets_loss = [[]] + [[fake_lm]] * 34 + [[other_lm]] * 25
        spec_loss = {"display": [640, 640], "start_ms": 0, "speaker": {"at_ms": 0, "box": [190/640, 180/640, 80/640, 80/640]}}
        partial_track = selected_track(frames_loss, dets_loss, spec_loss, stop_on_loss=False)
        self.assertEqual(spec_loss["track_stops"]["forward"][1], "speaker left view")
        self.assertEqual(sum(p is not None for p in partial_track), 34)

        # Direct scene change stop without crashing when stop_on_loss=False
        frames_cut = np.zeros((30, 64, 64, 3), dtype=np.uint8)
        frames_cut[15:] = 255
        spec_cut = {"display": [640, 640], "start_ms": 0, "speaker": {"at_ms": 200, "box": [190/640, 180/640, 80/640, 80/640]}}
        cut_track = selected_track(frames_cut, [[fake_lm]] * 30, spec_cut, stop_on_loss=False)
        self.assertEqual(spec_cut["track_stops"]["forward"][1], "scene change")
        self.assertEqual(sum(p is not None for p in cut_track), 15)

        vp_mod = types.ModuleType("preparation.detectors.mediapipe.video_process")
        vp_mod.VideoProcess = lambda: (lambda fr, _pts: np.zeros((len(fr), 96, 96, 3), dtype=np.uint8))
        fake_pkgs = {
            "preparation": types.ModuleType("preparation"),
            "preparation.detectors": types.ModuleType("preparation.detectors"),
            "preparation.detectors.mediapipe": types.ModuleType("preparation.detectors.mediapipe"),
            "preparation.detectors.mediapipe.video_process": vp_mod,
        }

        # Worker in lip mode across 3 chunks (0..36s), where speaker is visible 0..6s then leaves view for 6..36s:
        # Must decode 0..6s and merge adjacent skipped chunks cleanly without switching to other_lm!
        seen_slices = []

        def fake_decode(_torch, _model, _tokens, crops, _dev):
            seen_slices.append(len(crops))
            return ["First words while visible"]

        def fake_detect(frs, s):
            if s["start_ms"] == 0:
                return [[fake_lm]] * 150 + [[other_lm]] * (len(frs) - 150)
            return [[other_lm]] * len(frs)

        speaker_box = [190 / 640, 180 / 640, 80 / 640, 80 / 640]
        with patch.dict("sys.modules", fake_pkgs), \
             patch("plugins.studio.lipread.read_frames", side_effect=lambda p, s: np.zeros((round((s["end_ms"] - s["start_ms"]) / 40), 640, 640, 3), dtype=np.uint8)), \
             patch("plugins.studio.lipread_tracking.detect", side_effect=fake_detect), \
             patch("plugins.studio.lipread.check_motion"), \
             patch("plugins.studio.lipread_tracking.emit") as events:
            run_worker(
                Path("panel.mp4"),
                {"mode": "lip", "start_ms": 0, "end_ms": 36000, "display": [640, 640], "speaker": {"at_ms": 1000, "box": speaker_box}},
                lipread.read_frames,
                lipread.mouth_frames,
                lambda *_: ("m", "t"),
                fake_decode,
            )
            res = events.call_args.kwargs["result"]
            self.assertEqual(seen_slices, [150])
            self.assertEqual(res["estimated_transcript"], "First words while visible")
            self.assertEqual((res["cues"][0]["start_ms"], res["cues"][0]["end_ms"]), (0, 6000))
            self.assertTrue(any("12.000–36.000 s" in w for w in res["warnings"]))
            self.assertTrue(any("6.000–12.000 s" in w for w in res["warnings"]))

        # Worker in audiovisual mode over 0..36s when selected speaker disappears at 6s:
        # Whisper still decodes full soundtrack while tracking pauses for 6..36s.
        with patch("plugins.studio.lipread.read_frames", side_effect=lambda p, s: np.zeros((round((s["end_ms"] - s["start_ms"]) / 40), 640, 640, 3), dtype=np.uint8)), \
             patch("plugins.studio.lipread_tracking.detect", side_effect=fake_detect), \
             patch("plugins.studio.lipread.check_motion"), \
             patch("plugins.studio.lipread_tracking.emit") as events:
            run_worker(
                Path("panel.mp4"),
                {"mode": "audiovisual", "start_ms": 0, "end_ms": 36000, "display": [640, 640], "language": "en", "speaker": {"at_ms": 1000, "box": speaker_box}},
                lipread.read_frames,
                lipread.mouth_frames,
                lambda *_: (),
                lambda *_: ["unused"],
                read_audio=lambda *_: np.ones(16000 * 36, dtype=np.float32) * 0.2,
                decode_whisper=lambda *args, **kw: ("Audio transcript continues.", ["Alt"], None),
                load_whisper=lambda *_: "wh",
            )
            av = events.call_args.kwargs["result"]
            self.assertEqual(len(av["cues"]), 3)
            self.assertTrue(any("Face tracking paused during" in w for w in av["warnings"]))

    def test_lip_reading_dubbing_timeline_and_api(self):
        import shutil
        import wave
        import numpy as np
        from threading import Event
        from types import SimpleNamespace
        from PIL import Image
        from plugins.studio.lipread_dub import atempo_chain, build_dub_timeline, format_srt, mux_dubbed_video
        from plugins.studio.tests.test_studio_ui import encode_video

        self.assertEqual(atempo_chain(0.5), "atempo=0.8500")
        self.assertEqual(atempo_chain(2.0), "atempo=1.2500")
        srt = format_srt([{"start_ms": 0, "end_ms": 1250, "text": "Hello"}])
        self.assertIn("00:00:00,000 --> 00:00:01,250", srt)

        ffmpeg = shutil.which("ffmpeg")
        self.assertIsNotNone(ffmpeg)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            src = root / "clip.mp4"
            src.write_bytes(encode_video([Image.new("RGB", (128, 96), "navy") for _ in range(18)], 6, lambda: False).video)

            def write_wav(path, sec):
                with wave.open(str(path), "wb") as wav:
                    wav.setnchannels(1)
                    wav.setsampwidth(2)
                    wav.setframerate(16000)
                    samples = (np.sin(np.linspace(0, 200, int(16000 * sec))) * 8000).astype(np.int16)
                    wav.writeframes(samples.tobytes())

            w1 = root / "c1.wav"
            write_wav(w1, 1.5)
            dub_wav = root / "dub.wav"
            warnings = build_dub_timeline(ffmpeg, [({"start_ms": 200, "end_ms": 1000, "text": "Hi"}, w1)], 3000, dub_wav, Event())
            self.assertTrue(dub_wav.is_file())
            self.assertTrue(warnings)
            with wave.open(str(dub_wav), "rb") as wav:
                wav.setpos(int(1.1 * wav.getframerate()))
                self.assertFalse(np.frombuffer(wav.readframes(2400), dtype=np.int16).any())

            srt_file = root / "sub.srt"
            srt_file.write_text(srt, encoding="utf-8")
            out_mp4 = root / "dubbed.mp4"
            info = mux_dubbed_video(ffmpeg, src, dub_wav, srt_file, out_mp4, 3.0, "replace", 20, False, "h264", Event())
            self.assertTrue(out_mp4.is_file())
            self.assertEqual(len(info["audio"]), 1)

            # Full API / service test with mocked Speech TTS session.
            session = Mock()
            speech_meta = dict(model_type="tts_demo", name="Speech Demo", main_output=["audio"],
                               availability={"status": "available"})
            session.list_model_metadata.return_value = [speech_meta]
            session.get_model_def.return_value = dict(
                metadata=speech_meta, no_lora=True,
                audio_prompt_type_sources={"selection": ["", "A"]},
            )
            session.get_default_settings.return_value = {"audio_prompt_type": "", "seed": 7}
            session.get_model_settings.return_value = {"settings": []}
            session.merge_settings_with_defaults.side_effect = lambda s: dict(s)

            def fake_submit(settings):
                out_w = root / (settings["output_filename"].rstrip("_") + ".wav")
                write_wav(out_w, 1.9)
                h = Mock()
                h.result.return_value = SimpleNamespace(success=True, generated_files=[str(out_w)], errors=[])
                return h

            session.submit_task.side_effect = fake_submit
            service = StudioService(session_override=session, outputs_dir_override=folder)
            client = TestClient(create_app(service))
            rev = str(src.stat().st_mtime_ns)

            bad = client.post("/api/video/lipread/dub", json={
                "path": src.name, "revision": rev,
                "cues": [{"start_ms": 0, "end_ms": 1000, "text": "Hi"}],
                "model_type": "tts_demo", "mix_mode": "mix",
            })
            self.assertEqual(bad.status_code, 400)

            upload = service.upload_attachment("clip.mp4", src.read_bytes())
            ok = client.post("/api/video/lipread/dub", json={
                "path": upload["path"], "revision": upload["revision"],
                "cues": [
                    {"start_ms": 0, "end_ms": 1200, "text": "Hello world"},
                    {"start_ms": 1200, "end_ms": 2800, "text": "Second line"},
                ],
                "model_type": "tts_demo", "mix_mode": "replace", "attach_subtitles": True,
            })
            self.assertEqual(ok.status_code, 200, ok.text)
            job_id = ok.json()["jobs"][0]["id"]
            import time
            for _ in range(100):
                j = next(item for item in service.list_jobs() if item["id"] == job_id)
                if j["status"] not in ("queued", "running", "cancelling"):
                    break
                time.sleep(0.05)
            self.assertEqual(j["status"], "done", j)
            self.assertTrue(any(f.endswith(".mp4") and "Dubbed-" in f for f in j["outputs"]))
            self.assertFalse(list(root.glob("studioDub_*")))
            self.assertIn("trimmed", j["status_text"])
            result = Path(j["outputs"][0])
            self.assertEqual(result.parent, root)
            self.assertIn(result.name, [item["path"] for item in service.list_gallery()])
            self.assertEqual(service._read_sources(result)["video_source"], upload["path"])

    def test_lip_reading_multi_speaker_dubbing_and_validation(self):
        import shutil
        import time
        import wave
        import numpy as np
        from threading import Event
        from types import SimpleNamespace
        from PIL import Image
        from plugins.studio.lipread_dub import build_dub_timeline, format_srt
        from plugins.studio.tests.test_studio_ui import encode_video

        ffmpeg = shutil.which("ffmpeg")
        self.assertIsNotNone(ffmpeg)
        srt_labeled = format_srt(
            [
                {"start_ms": 0, "end_ms": 1000, "text": "Hello", "speaker_id": "spk-1"},
                {"start_ms": 500, "end_ms": 1500, "text": "Hi there", "speaker_id": None},
            ],
            speaker_names={"spk-1": "Alice"},
        )
        self.assertIn("Alice: Hello", srt_labeled)
        self.assertIn("\nHi there\n", srt_labeled)
        self.assertNotIn("Unassigned:", srt_labeled)

        with TemporaryDirectory() as folder:
            root = Path(folder)
            src = root / "scene.mp4"
            src.write_bytes(encode_video([Image.new("RGB", (128, 96), "teal") for _ in range(24)], 6, lambda: False).video)

            def write_wav(path, sec, freq=220):
                with wave.open(str(path), "wb") as wav:
                    wav.setnchannels(1)
                    wav.setsampwidth(2)
                    wav.setframerate(16000)
                    t = np.linspace(0, sec, int(16000 * sec), endpoint=False)
                    samples = (np.sin(2 * np.pi * freq * t) * 14000).astype(np.int16)
                    wav.writeframes(samples.tobytes())

            # Test overlapping multi-speaker mix limits peak cleanly (no hard int16 overflow clipping).
            w1 = root / "s1.wav"
            w2 = root / "s2.wav"
            write_wav(w1, 1.0, 220)
            write_wav(w2, 1.0, 330)
            mixed_wav = root / "mixed.wav"
            build_dub_timeline(
                ffmpeg,
                [
                    ({"start_ms": 0, "end_ms": 1000, "text": "A"}, w1),
                    ({"start_ms": 100, "end_ms": 1100, "text": "B"}, w2),
                ],
                2000,
                mixed_wav,
                Event(),
            )
            self.assertTrue(mixed_wav.is_file())
            with wave.open(str(mixed_wav), "rb") as wav:
                pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16)
                self.assertTrue(np.abs(pcm).max() > 1000)

            upload_vid = service_vid = None
            session = Mock()
            speech_meta = dict(
                model_type="tts_multi",
                name="Multi Speech",
                main_output=["audio"],
                availability={"status": "available"},
                capabilities={"audio_drive": True},
            )
            session.list_model_metadata.return_value = [speech_meta]
            session.get_model_def.return_value = dict(
                metadata=speech_meta,
                no_lora=True,
                audio_prompt_type_sources={"selection": ["", "A"]},
            )
            session.get_default_settings.return_value = {"audio_prompt_type": "", "seed": 5}
            session.get_model_settings.return_value = {"settings": []}
            session.merge_settings_with_defaults.side_effect = lambda s: dict(s)

            submitted = []

            def fake_submit(settings):
                submitted.append(dict(settings))
                out_w = root / f"{settings['output_filename'].rstrip('_')}.wav"
                write_wav(out_w, 0.8, 260)
                h = Mock()
                h.result.return_value = SimpleNamespace(success=True, generated_files=[str(out_w)], errors=[])
                return h

            session.submit_task.side_effect = fake_submit
            service = StudioService(session_override=session, outputs_dir_override=folder)
            client = TestClient(create_app(service))

            upload_vid = service.upload_attachment("scene.mp4", src.read_bytes())
            v_alice = root / "alice.wav"
            v_bob = root / "bob.wav"
            write_wav(v_alice, 0.5, 180)
            write_wav(v_bob, 0.5, 440)
            up_alice = service.upload_attachment("alice.wav", v_alice.read_bytes())
            up_bob = service.upload_attachment("bob.wav", v_bob.read_bytes())

            # Duplicate speaker IDs -> 400
            dup = client.post("/api/video/lipread/dub", json={
                "path": upload_vid["path"], "revision": upload_vid["revision"],
                "cues": [{"start_ms": 0, "end_ms": 800, "text": "Hi", "speaker_id": "spk-1"}],
                "speakers": [{"id": "spk-1", "name": "A"}, {"id": "spk-1", "name": "B"}],
                "model_type": "tts_multi",
            })
            self.assertEqual(dup.status_code, 400)

            # Unknown speaker_id -> 400
            unk = client.post("/api/video/lipread/dub", json={
                "path": upload_vid["path"], "revision": upload_vid["revision"],
                "cues": [{"start_ms": 0, "end_ms": 800, "text": "Hi", "speaker_id": "spk-99"}],
                "speakers": [{"id": "spk-1", "name": "Alice"}],
                "model_type": "tts_multi",
            })
            self.assertEqual(unk.status_code, 400)

            # Same-speaker overlap -> 400
            same_ov = client.post("/api/video/lipread/dub", json={
                "path": upload_vid["path"], "revision": upload_vid["revision"],
                "cues": [
                    {"start_ms": 0, "end_ms": 1200, "text": "One", "speaker_id": "spk-1"},
                    {"start_ms": 900, "end_ms": 1800, "text": "Two", "speaker_id": "spk-1"},
                ],
                "speakers": [{"id": "spk-1", "name": "Alice"}],
                "model_type": "tts_multi",
            })
            self.assertEqual(same_ov.status_code, 400)

            # Missing/expired speaker voice reference -> 400
            missing_ref = client.post("/api/video/lipread/dub", json={
                "path": upload_vid["path"], "revision": upload_vid["revision"],
                "cues": [{"start_ms": 0, "end_ms": 800, "text": "Hi", "speaker_id": "spk-1"}],
                "speakers": [{"id": "spk-1", "name": "Alice", "audio_guide": "studio_uploads/deleted.wav"}],
                "model_type": "tts_multi",
            })
            self.assertEqual(missing_ref.status_code, 400)
            self.assertIn("Alice", missing_ref.text)

            # All speakers muted -> 400
            all_muted = client.post("/api/video/lipread/dub", json={
                "path": upload_vid["path"], "revision": upload_vid["revision"],
                "cues": [{"start_ms": 0, "end_ms": 800, "text": "Hi", "speaker_id": "spk-1"}],
                "speakers": [{"id": "spk-1", "name": "Alice", "muted": True}],
                "model_type": "tts_multi",
            })
            self.assertEqual(all_muted.status_code, 400)

            # Valid multi-speaker request: Alice + Bob overlapping, Charlie default voice, Dave muted excluded!
            res = client.post("/api/video/lipread/dub", json={
                "path": upload_vid["path"], "revision": upload_vid["revision"],
                "cues": [
                    {"start_ms": 0, "end_ms": 1200, "text": "Hello from Alice", "speaker_id": "spk-1"},
                    {"start_ms": 400, "end_ms": 1600, "text": "Bob replies", "speaker_id": "spk-2"},
                    {"start_ms": 1800, "end_ms": 2600, "text": "Default voice cue", "speaker_id": "spk-3"},
                    {"start_ms": 2700, "end_ms": 3400, "text": "Muted skipped", "speaker_id": "spk-4"},
                ],
                "speakers": [
                    {"id": "spk-1", "name": "Alice", "audio_guide": up_alice["path"], "muted": False},
                    {"id": "spk-2", "name": "Bob", "audio_guide": up_bob["path"], "muted": False},
                    {"id": "spk-3", "name": "Charlie", "audio_guide": None, "muted": False},
                    {"id": "spk-4", "name": "Dave", "audio_guide": up_bob["path"], "muted": True},
                ],
                "model_type": "tts_multi",
                "mix_mode": "replace",
                "attach_subtitles": True,
                "include_speaker_labels": True,
            })
            self.assertEqual(res.status_code, 200, res.text)
            job_id = res.json()["jobs"][0]["id"]
            for _ in range(100):
                j = next(item for item in service.list_jobs() if item["id"] == job_id)
                if j["status"] not in ("queued", "running", "cancelling"):
                    break
                time.sleep(0.05)
            self.assertEqual(j["status"], "done", j)
            self.assertEqual(len(submitted), 3)
            self.assertEqual([s["prompt"] for s in submitted], ["Hello from Alice", "Bob replies", "Default voice cue"])
            self.assertEqual(submitted[0].get("audio_guide"), str((root / up_alice["path"]).resolve()))
            self.assertEqual(submitted[1].get("audio_guide"), str((root / up_bob["path"]).resolve()))
            self.assertFalse(submitted[2].get("audio_guide"))  # No leakage from Alice/Bob!
            self.assertTrue(any(f.endswith(".mp4") and "Dubbed-" in f for f in j["outputs"]))
            self.assertFalse(list(root.glob("studioDub_*")))

            # 600-cue limit still rejects 601 combined cues
            too_many = client.post("/api/video/lipread/dub", json={
                "path": upload_vid["path"], "revision": upload_vid["revision"],
                "cues": [{"start_ms": i * 5, "end_ms": i * 5 + 4, "text": "x", "speaker_id": f"spk-{(i % 2) + 1}"} for i in range(601)],
                "speakers": [{"id": "spk-1", "name": "Alice"}, {"id": "spk-2", "name": "Bob"}],
                "model_type": "tts_multi",
            })
            self.assertEqual(too_many.status_code, 422)


class SubtitleSegmentationTests(TestCase):
    def test_audio_word_timestamp_segmentation_english_and_arabic(self):
        from plugins.studio.lipread_segment import segment_timed_words

        # English: two sentences separated by a 600 ms pause.
        words = [
            {"text": "Hello", "start_ms": 100, "end_ms": 450},
            {"text": "everyone,", "start_ms": 470, "end_ms": 950},
            {"text": "welcome.", "start_ms": 980, "end_ms": 1450},
            {"text": "Today", "start_ms": 2050, "end_ms": 2400},
            {"text": "we", "start_ms": 2420, "end_ms": 2600},
            {"text": "test", "start_ms": 2620, "end_ms": 2950},
            {"text": "subtitles.", "start_ms": 2980, "end_ms": 3600},
        ]
        segs = segment_timed_words(words, 0, 4000)
        self.assertEqual(len(segs), 2)
        self.assertEqual(segs[0]["text"], "Hello everyone, welcome.")
        self.assertEqual(segs[1]["text"], "Today we test subtitles.")
        self.assertGreaterEqual(segs[1]["start_ms"] - segs[0]["end_ms"], 300)
        self.assertTrue(all(s["timing_source"] == "whisper_word" for s in segs))
        self.assertEqual(" ".join(s["text"] for s in segs).split(), [w["text"] for w in words])

        # Arabic RTL preservation and clause/pause segmentation.
        ar_words = [
            {"text": "مرحبا", "start_ms": 0, "end_ms": 500},
            {"text": "بكم", "start_ms": 520, "end_ms": 900},
            {"text": "في", "start_ms": 920, "end_ms": 1150},
            {"text": "الاستوديو،", "start_ms": 1170, "end_ms": 1800},
            {"text": "كيف", "start_ms": 2400, "end_ms": 2800},
            {"text": "حالكم", "start_ms": 2820, "end_ms": 3300},
            {"text": "اليوم؟", "start_ms": 3320, "end_ms": 3900},
        ]
        ar_segs = segment_timed_words(ar_words, 0, 4200)
        self.assertEqual(len(ar_segs), 2)
        self.assertEqual(ar_segs[0]["text"], "مرحبا بكم في الاستوديو،")
        self.assertEqual(ar_segs[1]["text"], "كيف حالكم اليوم؟")

    def test_visual_pause_missing_faces_and_fallback_segmentation(self):
        import numpy as np
        from plugins.studio.lipread_segment import segment_from_activity, validate_segments

        # 8.6s visual utterance with a genuine 600ms pause at frames 85..100 (3400..4000 ms)
        # and leading missing-face frames 0..19 (0..800 ms).
        activity = np.full(215, 2.5, dtype=float)
        activity[85:100] = 0.2
        # Brief 2-frame closure should NOT trigger a split.
        activity[40:42] = 0.1
        valid_mask = [False] * 20 + [True] * 195
        text = "I AM GOING TO START A NEW TEST AND THEN WE WILL SEE IT WORK"
        segs = segment_from_activity(text, 0, 8600, activity=activity, step_ms=40, valid_mask=valid_mask, source="visual_estimated")
        self.assertGreaterEqual(len(segs), 2)
        self.assertGreaterEqual(segs[0]["start_ms"], 800)
        self.assertEqual(" ".join(s["text"] for s in segs).split(), text.split())
        self.assertTrue(all(segs[i]["end_ms"] <= segs[i + 1]["start_ms"] for i in range(len(segs) - 1)))

        # Missing timing fallback: long text without pauses still preserves words proportionally.
        prop = segment_from_activity(
            "THIS IS A VERY LONG SINGLE UTTERANCE WITHOUT ANY PAUSES OR PUNCTUATION MARKS AT ALL SO IT NEEDS SPLITTING",
            0, 9000, activity=None, source="visual_estimated",
        )
        self.assertGreaterEqual(len(prop), 2)
        self.assertEqual(" ".join(s["text"] for s in prop).split(),
                         "THIS IS A VERY LONG SINGLE UTTERANCE WITHOUT ANY PAUSES OR PUNCTUATION MARKS AT ALL SO IT NEEDS SPLITTING".split())
        self.assertTrue(any(s["timing_source"] == "proportional_estimated" for s in prop))

        # Short intact utterance stays 1 cue; validate_segments rejects word loss.
        short = segment_from_activity("HELLO WORLD", 0, 1800, activity=None)
        self.assertEqual(len(short), 1)
        guarded = validate_segments([{"start_ms": 0, "end_ms": 900, "text": "HELLO"}], "HELLO WORLD", 0, 1800)
        self.assertEqual(len(guarded), 1)
        self.assertEqual(guarded[0]["text"], "HELLO WORLD")

    def test_worker_segments_cues_and_clears_split_alternatives(self):
        import numpy as np
        from plugins.studio.lipread_tracking import run as run_worker

        events = []
        with patch("plugins.studio.lipread_tracking.emit", side_effect=lambda **kw: events.append(kw)):
            # Mocked Whisper returning word timestamps across two sentences -> 2 cues, alternatives cleared on split.
            run_worker(
                Path("av.mp4"),
                {"mode": "audio", "language": "en", "start_ms": 0, "end_ms": 5000},
                read_frames=lambda *_: None,
                mouth_frames=lambda *_, **__: None,
                load_model=lambda *_: None,
                decode_candidates=lambda *_: ["X"],
                read_audio=lambda *_: np.ones(16000 * 5, dtype=np.float32) * 0.1,
                load_whisper=lambda *_: ("m", "p", None, None),
                decode_whisper=lambda *_, **__: (
                    "First sentence here. Second sentence now.",
                    ["Alt whole chunk"],
                    [
                        {"text": "First", "start_ms": 100, "end_ms": 500},
                        {"text": "sentence", "start_ms": 520, "end_ms": 1000},
                        {"text": "here.", "start_ms": 1020, "end_ms": 1500},
                        {"text": "Second", "start_ms": 2300, "end_ms": 2800},
                        {"text": "sentence", "start_ms": 2820, "end_ms": 3400},
                        {"text": "now.", "start_ms": 3420, "end_ms": 4200},
                    ],
                ),
            )
        res = events[-1]["result"]
        self.assertEqual(len(res["cues"]), 2)
        self.assertEqual(res["cues"][0]["estimated_transcript"], "First sentence here.")
        self.assertEqual(res["cues"][1]["estimated_transcript"], "Second sentence now.")
        self.assertEqual(res["cues"][0]["alternatives"], [])
        self.assertEqual(res["cues"][0]["timing_source"], "whisper_word")
        self.assertEqual(res["estimated_transcript"], "First sentence here. Second sentence now.")

    def test_multi_subtitle_chunk_overlap_and_skipped_visual_activity(self):
        import numpy as np
        from plugins.studio.lipread_tracking import InsufficientFaceCoverage, run as run_worker

        # Finding 2: Chunk 1 has 2 sentences; Chunk 2 overlaps across both sentences ("left. Go home.").
        # Also verify a third non-overlapping chunk keeps legitimate repeated dialogue.
        chunk_outputs = iter([
            (
                "We left. Go home.",
                [],
                [
                    {"text": "We", "start_ms": 200, "end_ms": 800},
                    {"text": "left.", "start_ms": 850, "end_ms": 1400},
                    {"text": "Go", "start_ms": 2400, "end_ms": 2900},
                    {"text": "home.", "start_ms": 2950, "end_ms": 3600},
                ],
            ),
            (
                "left. Go home. Next we sing.",
                [],
                [
                    {"text": "left.", "start_ms": 0, "end_ms": 100},
                    {"text": "Go", "start_ms": 120, "end_ms": 200},
                    {"text": "home.", "start_ms": 220, "end_ms": 320},
                    {"text": "Next", "start_ms": 500, "end_ms": 900},
                    {"text": "we", "start_ms": 920, "end_ms": 1200},
                    {"text": "sing.", "start_ms": 1220, "end_ms": 1800},
                ],
            ),
            (
                "Next we sing.",
                [],
                [
                    {"text": "Next", "start_ms": 100, "end_ms": 500},
                    {"text": "we", "start_ms": 520, "end_ms": 800},
                    {"text": "sing.", "start_ms": 820, "end_ms": 1400},
                ],
            ),
        ])
        events = []
        # Create continuous audio with zero pauses at chunk 1/2 cut (15s) so pad=240 triggers,
        # and a genuine pause at chunk 2/3 cut (30s) so pad=0 preserves non-overlapping repeat.
        audio = np.ones(16000 * 40, dtype=np.float32) * 0.2
        audio[16000 * 26 : 16000 * 28] = 0.0  # pause near 27s (chunk 2/3 ideal ~26.6s)
        with patch("plugins.studio.lipread_tracking.emit", side_effect=lambda **kw: events.append(kw)):
            run_worker(
                Path("long_av.mp4"),
                {"mode": "audio", "language": "en", "start_ms": 0, "end_ms": 40000},
                read_frames=lambda *_: None,
                mouth_frames=lambda *_, **__: None,
                load_model=lambda *_: None,
                decode_candidates=lambda *_: ["X"],
                read_audio=lambda *_: audio,
                load_whisper=lambda *_: ("m", "p", None, None),
                decode_whisper=lambda *_, **__: next(chunk_outputs),
            )
        res = events[-1]["result"]
        self.assertEqual(res["estimated_transcript"], "We left. Go home. Next we sing. Next we sing.")
        self.assertEqual([c["estimated_transcript"] for c in res["cues"]],
                         ["We left.", "Go home.", "Next we sing.", "Next we sing."])

        # Finding 3: skipped first section -> surviving second section still uses visual_activity & visual pauses.
        surv_crops = np.full((250, 88, 88, 3), 120, dtype=np.uint8)
        # Active motion everywhere except frames 100..120 (800 ms visual pause at 4.0..4.8 s into surviving chunk).
        for f in range(250):
            if not 100 <= f < 120:
                surv_crops[f, 30:58, 20:68] = (f * 37) % 255
        call_idx = [0]

        def fake_mouth(path, s, require_motion=True):
            call_idx[0] += 1
            if call_idx[0] == 1:
                raise InsufficientFaceCoverage("No consistent face.")
            s["track"] = [[0.1, 0.1, 0.2, 0.2]] * 250
            s["openings"] = [0.1 if 100 <= i < 120 else (0.1 + 0.1 * (i % 3)) for i in range(250)]
            return surv_crops, 1.0

        events2 = []
        with patch("plugins.studio.lipread_tracking.emit", side_effect=lambda **kw: events2.append(kw)):
            run_worker(
                Path("skip.mp4"),
                {"mode": "lip", "start_ms": 0, "end_ms": 20000, "display": [640, 480]},
                read_frames=lambda *_: None,
                mouth_frames=fake_mouth,
                load_model=lambda *_: ("m", "t"),
                decode_candidates=lambda *_: ["HELLO THERE FRIEND WE ARE TESTING THIS NOW"],
            )
        res2 = events2[-1]["result"]
        self.assertGreaterEqual(len(res2["cues"]), 2)
        self.assertEqual(res2["cues"][0]["timing_source"], "visual_estimated")
        self.assertTrue(any(res2["cues"][i + 1]["start_ms"] - res2["cues"][i]["end_ms"] >= 400
                            for i in range(len(res2["cues"]) - 1)))
        self.assertEqual(res2["estimated_transcript"], "HELLO THERE FRIEND WE ARE TESTING THIS NOW")

    def test_natural_sentence_boundaries_and_dub_limit_boundaries(self):
        import shutil
        import wave
        import numpy as np
        from threading import Event
        from pydantic import ValidationError
        from plugins.studio.api import LipDubRequest
        from plugins.studio.lipread_dub import MAX_DUB_CUES, build_dub_timeline
        from plugins.studio.lipread_segment import segment_from_activity

        text = "AND THEN ONE BOY DIED YOU FEEL LIKE THAT DON'T YOU"
        segs = segment_from_activity(text, 8640, 17263, activity=None, source="visual_estimated")
        self.assertEqual([s["text"] for s in segs], [
            "AND THEN ONE BOY DIED",
            "YOU FEEL LIKE THAT",
            "DON'T YOU",
        ])
        self.assertEqual(" ".join(s["text"] for s in segs).split(), text.split())

        ar_text = "مرحبا بكم في الاستوديو الآن نحن نختبر تقسيم الجمل بشكل طبيعي ومرتب جدا"
        ar_segs = segment_from_activity(ar_text, 0, 9000, activity=None, source="visual_estimated")
        self.assertEqual(" ".join(s["text"] for s in ar_segs).split(), ar_text.split())
        self.assertFalse(any(s["text"].endswith(("في", "من", "على")) for s in ar_segs))

        # Finding 5: boundary tests at 199, 200, 201 and MAX_DUB_CUES + 1.
        for count in (199, 200, 201, MAX_DUB_CUES):
            req = LipDubRequest(
                path="clip.mp4",
                revision="123",
                model_type="tts_demo",
                cues=[{"start_ms": i * 500, "end_ms": i * 500 + 400, "text": f"Line {i}"} for i in range(count)],
            )
            self.assertEqual(len(req.cues), count)
        with self.assertRaises(ValidationError):
            LipDubRequest(
                path="clip.mp4",
                revision="123",
                model_type="tts_demo",
                cues=[{"start_ms": i * 500, "end_ms": i * 500 + 400, "text": f"Line {i}"} for i in range(MAX_DUB_CUES + 1)],
            )

        # Verify batched build_dub_timeline works cleanly across >24 (e.g. 36) cues using inline -filter_complex.
        ffmpeg = shutil.which("ffmpeg")
        self.assertIsNotNone(ffmpeg)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            wav_path = root / "tone.wav"
            with wave.open(str(wav_path), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes((np.ones(4000, dtype=np.int16) * 500).tobytes())
            cue_files = [({"start_ms": i * 300, "end_ms": i * 300 + 250, "text": "Hi"}, wav_path) for i in range(36)]
            out_wav = root / "batched_dub.wav"
            from plugins.studio import lipread_dub
            seen_args = []
            orig_render = lipread_dub.render_copy
            def spy_render(cmd_ffmpeg, args, *a, **kw):
                seen_args.append(list(args))
                return orig_render(cmd_ffmpeg, args, *a, **kw)
            with patch("plugins.studio.lipread_dub.render_copy", side_effect=spy_render):
                build_dub_timeline(ffmpeg, cue_files, 12000, out_wav, Event())
            self.assertTrue(out_wav.is_file())
            self.assertEqual(len(seen_args), 3)  # 24 + 12 cues + final 2-batch merge
            self.assertTrue(all("-filter_complex" in a and "-filter_complex_script" not in a for a in seen_args))


class DownloadSizeTests(TestCase):
    def test_remaining_download(self):
        from plugins.studio import download_size as sizes

        host = Mock()
        host.get_model_def.return_value = {"VAE_URLs": ["https://example.org/vae"]}
        deps = host._get_dropdown_deps.return_value
        deps.get_model_recursive_prop.return_value = []
        deps.get_local_model_filename.return_value = "installed"
        host.get_base_model_type.return_value = "demo"
        handler = Mock()
        handler.query_model_files.return_value = []
        host.model_types_handlers = {"demo": handler}
        session = Mock()
        session._ensure_runtime.return_value.module = host
        service = StudioService(session_override=session)
        files = [{"filename": "https://example.org/" + name} for name in ("int8", "encoder", "encoder")]
        sizes._file_size.cache_clear()
        self.addCleanup(sizes._file_size.cache_clear)
        with patch.object(sizes.constants, "HF_HUB_OFFLINE", False), patch.object(
                sizes.model_dropdowns, "get_missing_core_file_entries_for_status", return_value=files
        ), patch.object(sizes.requests, "head") as head:
            from unittest.mock import MagicMock
            response = MagicMock()
            response.__enter__.return_value = SimpleNamespace(status_code=200, headers={"Content-Length": "100"})
            head.side_effect = [response, TimeoutError(), response]
            client = TestClient(create_app(service))
            url = "/api/models/demo/download-size"
            self.assertIsNone(client.get(url).json()["download_size_bytes"])
            self.assertEqual(client.get(url).json()["download_size_bytes"], 200)
            self.assertEqual(head.call_count, 3)
            self.assertTrue(head.call_args.kwargs["allow_redirects"])

    def test_persistent_cache_and_fingerprint_invalidation(self):
        from unittest.mock import MagicMock
        from plugins.studio import download_size as sizes

        with TemporaryDirectory() as tmp:
            host = Mock()
            host.get_model_def.return_value = {
                "metadata": {"main_output": ["video"], "availability": {"status": "partial"}},
            }
            deps = host._get_dropdown_deps.return_value
            deps.get_model_recursive_prop.return_value = []
            deps.get_local_model_filename.return_value = "installed"
            host.get_base_model_type.return_value = "demo"
            handler = Mock()
            handler.query_model_files.return_value = []
            host.model_types_handlers = {"demo": handler}
            session = Mock()
            session._ensure_runtime.return_value.module = host
            session.list_model_metadata.return_value = [
                {"model_type": "demo", "name": "Demo", "main_output": ["video"], "availability": {"status": "partial"}}
            ]
            session.get_model_def.return_value = host.get_model_def.return_value

            sizes.clear_caches()
            self.addCleanup(sizes.clear_caches)

            def make_head_resp(length):
                resp = MagicMock()
                resp.__enter__.return_value = SimpleNamespace(status_code=200, headers={"Content-Length": str(length)})
                return resp

            missing = [{"filename": "https://example.org/a"}, {"filename": "https://example.org/b"}]
            with patch.object(sizes.constants, "HF_HUB_OFFLINE", False), patch.object(
                    sizes.model_dropdowns, "get_missing_core_file_entries_for_status", side_effect=lambda *_: list(missing)
            ), patch.object(sizes.requests, "head", side_effect=[make_head_resp(100), make_head_resp(250)]) as head:
                svc1 = StudioService(session_override=session, outputs_dir_override=tmp)
                client1 = TestClient(create_app(svc1))
                self.assertEqual(client1.get("/api/models/demo/download-size").json()["download_size_bytes"], 350)
                self.assertEqual(head.call_count, 2)
                self.assertTrue((Path(tmp) / ".studio-download-sizes.json").is_file())

            # Fresh StudioService instance after restart, offline: returns cached size with 0 HEAD calls.
            with patch.object(sizes.constants, "HF_HUB_OFFLINE", True), patch.object(
                    sizes.model_dropdowns, "get_missing_core_file_entries_for_status", side_effect=lambda *_: list(missing)
            ), patch.object(sizes.requests, "head", side_effect=AssertionError("unexpected HEAD")):
                svc2 = StudioService(session_override=session, outputs_dir_override=tmp)
                client2 = TestClient(create_app(svc2))
                self.assertEqual(client2.get("/api/models/demo/download-size").json()["download_size_bytes"], 350)
                catalog = client2.get("/api/catalog").json()["models"]
                self.assertEqual(catalog[0]["download_size_bytes"], 350)

            # File 'a' installed -> fingerprint shrinks to ['b']. Still 0 network calls because 'b' URL size is cached!
            missing = [{"filename": "https://example.org/b"}]
            with patch.object(sizes.constants, "HF_HUB_OFFLINE", True), patch.object(
                    sizes.model_dropdowns, "get_missing_core_file_entries_for_status", side_effect=lambda *_: list(missing)
            ), patch.object(sizes.requests, "head", side_effect=AssertionError("unexpected HEAD")):
                self.assertEqual(client2.get("/api/models/demo/download-size").json()["download_size_bytes"], 250)
                self.assertEqual(client2.get("/api/catalog").json()["models"][0]["download_size_bytes"], 250)

            # New file 'c' added -> only 'c' is fetched; 'b' comes from disk URL cache.
            missing = [{"filename": "https://example.org/b"}, {"filename": "https://example.org/c"}]
            with patch.object(sizes.constants, "HF_HUB_OFFLINE", False), patch.object(
                    sizes.model_dropdowns, "get_missing_core_file_entries_for_status", side_effect=lambda *_: list(missing)
            ), patch.object(sizes.requests, "head", side_effect=[make_head_resp(400)]) as head:
                self.assertEqual(client2.get("/api/models/demo/download-size").json()["download_size_bytes"], 650)
                self.assertEqual(head.call_count, 1)

            # All files installed -> clears stale target and returns None.
            missing = []
            with patch.object(sizes.constants, "HF_HUB_OFFLINE", True), patch.object(
                    sizes.model_dropdowns, "get_missing_core_file_entries_for_status", side_effect=lambda *_: list(missing)
            ):
                self.assertIsNone(client2.get("/api/models/demo/download-size").json()["download_size_bytes"])
                self.assertIsNone(client2.get("/api/catalog").json()["models"][0]["download_size_bytes"])

    def test_huggingface_x_linked_size_and_unlisted_folder(self):
        from unittest.mock import MagicMock
        from plugins.studio import download_size as sizes

        with TemporaryDirectory() as tmp:
            cache = sizes.DownloadSizeCache(Path(tmp) / ".studio-download-sizes.json")
            host = Mock()
            host.get_model_def.return_value = {"VAE_URLs": []}
            deps = host._get_dropdown_deps.return_value
            deps.get_model_recursive_prop.return_value = []
            host.get_base_model_type.return_value = "demo"
            handler = Mock()
            handler.query_model_files.return_value = [
                {
                    "repoId": "DeepBeepMeep/Demo",
                    "sourceFolderList": ["weights", "unlisted_dir"],
                    "targetFolderList": [None, None],
                    "fileList": [["main.safetensors"], []],
                }
            ]
            host.model_types_handlers = {"demo": handler}
            host.fl.locate_file.return_value = None
            host.fl.locate_folder.return_value = None

            sizes.clear_caches()
            self.addCleanup(sizes.clear_caches)

            head_resp = MagicMock()
            head_resp.__enter__.return_value = SimpleNamespace(
                status_code=302,
                headers={"X-Linked-Size": "500"},
            )
            tree_resp = SimpleNamespace(
                status_code=200,
                json=lambda: [
                    {"type": "file", "path": "unlisted_dir/a.bin", "size": 120},
                    {"type": "file", "path": "unlisted_dir/b.bin", "size": 80},
                ],
            )
            with patch.object(sizes.constants, "HF_HUB_OFFLINE", False), patch.object(
                    sizes.model_dropdowns, "get_missing_core_file_entries_for_status", return_value=[]
            ), patch.object(sizes.requests, "head", return_value=head_resp) as head, patch.object(
                    sizes.requests, "get", return_value=tree_resp
            ) as get:
                total = sizes.remaining_bytes(host, "demo", cache=cache)
                self.assertEqual(total, 700)
                self.assertFalse(head.call_args.kwargs["allow_redirects"])
                self.assertEqual(get.call_count, 1)

            # Cached tree and sizes survive offline cache-only lookup.
            with patch.object(sizes.constants, "HF_HUB_OFFLINE", True), patch.object(
                    sizes.model_dropdowns, "get_missing_core_file_entries_for_status", return_value=[]
            ), patch.object(sizes.requests, "head", side_effect=AssertionError("unexpected HEAD")), patch.object(
                    sizes.requests, "get", side_effect=AssertionError("unexpected GET")
            ):
                self.assertEqual(sizes.remaining_bytes(host, "demo", cache=cache, cache_only=True), 700)

    def test_soundtrack_postprocess_and_preset_download_sizes(self):
        from unittest.mock import MagicMock
        from plugins.studio import download_size as sizes

        with TemporaryDirectory() as tmp:
            session = Mock()
            session.list_model_metadata.return_value = []
            session.get_model_def.return_value = {
                "metadata": {"main_output": ["video"]},
                "no_lora": False,
            }
            session.get_default_settings.return_value = {"num_inference_steps": 8}
            session.list_loras.return_value = {"loras": []}
            session.get_model_settings.side_effect = lambda model, profile_id=None, **kw: (
                {"content": {"activated_loras": ["https://example.org/fast_lora.safetensors"], "loras_multipliers": "1.0"}}
                if profile_id else {"settings": [{"id": "preset:folder/fast.json"}]}
            )
            svc = StudioService(session_override=session, outputs_dir_override=tmp)
            client = TestClient(create_app(svc))

            sizes.clear_caches()
            self.addCleanup(sizes.clear_caches)

            def make_head_resp(length):
                resp = MagicMock()
                resp.__enter__.return_value = SimpleNamespace(status_code=200, headers={"Content-Length": str(length)})
                return resp

            # 1) Preset download size + model_schema cache hydration.
            with patch.object(sizes.constants, "HF_HUB_OFFLINE", False), patch.object(
                    sizes.requests, "head", return_value=make_head_resp(123456)
            ) as head:
                res = client.get("/api/models/demo/presets/preset:folder/fast.json/download-size")
                self.assertEqual(res.status_code, 200, res.text)
                self.assertEqual(res.json()["download_size_bytes"], 123456)
                self.assertEqual(head.call_count, 1)

            with patch.object(sizes.constants, "HF_HUB_OFFLINE", True), patch.object(
                    sizes.requests, "head", side_effect=AssertionError("unexpected HEAD")
            ):
                schema = client.get("/api/models/demo").json()
                self.assertEqual(schema["presets"][0]["download_size_bytes"], 123456)

            # 2) Soundtrack download size.
            fake_handler = Mock()
            fake_handler.enabled.return_value = True
            fake_handler.query_download_defs.return_value = [
                {"repoId": "DeepBeepMeep/Wan2.1", "sourceFolderList": ["mmaudio"], "fileList": [["v1.pth"]]}
            ]
            with patch("postprocessing.audio_processors.find_processor", return_value=fake_handler), patch(
                    "shared.utils.files_locator.locate_file", return_value=None
            ), patch("shared.utils.files_locator.locate_folder", return_value=None), patch.object(
                    sizes.constants, "HF_HUB_OFFLINE", False
            ), patch.object(sizes.requests, "head", return_value=make_head_resp(777)):
                res = client.get("/api/models/studio_mmaudio/download-size")
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.json()["download_size_bytes"], 777)

            # 3) Postprocess download size + /api/postprocess/catalog cache hydration.
            fake_proc = {"id": "realesrgan", "label": "RealESRGAN x4", "type": "spatial_upsampling", "status": "enabled"}
            fake_upscaler = Mock()
            fake_upscaler.query_checkpoint_inventory.return_value = [
                {
                    "name": "RealESRGAN x4",
                    "variant": "",
                    "download_defs": [{"repoId": "DeepBeepMeep/Upscalers", "sourceFolderList": ["sr"], "fileList": [["realesrgan.pth"]]}],
                }
            ]
            with patch("postprocessing.catalog.query_processes", side_effect=lambda *_, **__: [dict(fake_proc)]), patch(
                    "postprocessing.catalog.find_processes", side_effect=lambda *_, **__: [dict(fake_proc)]
            ), patch("postprocessing.catalog.call_processes", side_effect=lambda ps: ps), patch(
                    "postprocessing.spatial_upsamplers.upsampler_handlers", return_value=[fake_upscaler]
            ), patch("shared.utils.files_locator.locate_file", return_value=None), patch(
                    "shared.utils.files_locator.locate_folder", return_value=None
            ), patch.object(sizes.constants, "HF_HUB_OFFLINE", False), patch.object(
                    sizes.requests, "head", return_value=make_head_resp(999000)
            ):
                res = client.get("/api/postprocess/image/realesrgan/download-size")
                self.assertEqual(res.status_code, 200, res.text)
                self.assertEqual(res.json()["download_size_bytes"], 999000)

                with patch.object(sizes.requests, "head", side_effect=AssertionError("unexpected HEAD")):
                    cat = client.get("/api/postprocess/catalog").json()
                    self.assertEqual(cat["image"][0]["download_size_bytes"], 999000)


def _png_bytes(size=(8, 8)):
    """Real PNG bytes: upload_attachment decode-checks images since v0.8.1."""
    buffer = io.BytesIO()
    Image.new("RGB", size).save(buffer, format="PNG")
    return buffer.getvalue()


class EnhanceTests(TestCase):
    def test_presets_are_generic_and_complete(self):
        from plugins.studio import enhance

        self.assertEqual([p["id"] for p in enhance.PRESETS], ["realistic", "animation", "cgi"])
        for preset in enhance.PRESETS:
            self.assertTrue(preset["prompt"])
            self.assertTrue(preset["engines"])
            for word in ("Syl", "elf", "feather", "forest"):
                self.assertNotIn(word, preset["prompt"])
        realistic = enhance.find_preset("realistic")
        self.assertEqual(enhance.find_engine(realistic, None)["id"], "faithful")
        self.assertIn("visible pores", realistic["prompt"])
        with self.assertRaises(ValueError):
            enhance.find_preset("nope")
        with self.assertRaises(ValueError):
            enhance.find_engine(realistic, "nope")
        catalog = enhance.public_catalog({"faithful": {"download_needed": False}})
        self.assertNotIn("prompt", json.dumps(catalog))
        self.assertEqual(catalog["presets"][0]["engines"][0]["download_needed"], False)

    def test_match_processor_and_blend(self):
        from PIL import PngImagePlugin
        from plugins.studio import enhance

        processes = [
            {"id": "seedvr2_7b", "label": "SeedVR2 7B"},
            {"id": "seedvr2", "label": "SeedVR2 3B"},
            {"id": "flashvsr_two", "label": "FlashVSR+ Two Pass"},
            {"id": "flashvsrplus", "label": "FlashVSR+ Turbo"},
        ]
        realistic = enhance.find_preset("realistic")
        self.assertEqual(enhance.match_processor(processes, enhance.find_engine(realistic, "cleanest"))["id"], "seedvr2")
        self.assertEqual(enhance.match_processor(processes, enhance.find_engine(realistic, "faithful"))["id"], "flashvsrplus")
        self.assertIsNone(enhance.match_processor([], enhance.find_engine(realistic, "faithful")))
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.png"
            output = Path(directory) / "output.png"
            Image.new("RGB", (8, 8), (0, 0, 0)).save(source)
            meta = PngImagePlugin.PngInfo()
            meta.add_text("parameters", '{"model_type":"minimax_h3_image_pruned"}')
            Image.new("RGBA", (8, 8), (200, 200, 200, 128)).save(output, pnginfo=meta)
            enhance.blend_with_source(output, source, 0.75)
            with Image.open(output) as blended:
                self.assertEqual(blended.mode, "RGBA")
                self.assertEqual(blended.getpixel((0, 0)), (150, 150, 150, 128))
                self.assertEqual(blended.info.get("parameters"), '{"model_type":"minimax_h3_image_pruned"}')

    def test_enhance_routing(self):
        session = Mock()
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=session, outputs_dir_override=directory)
            image = Path(directory) / "photo.png"
            Image.new("RGB", (16, 16)).save(image)
            revision = str(image.stat().st_mtime_ns)
            catalog = {"image": [
                {"id": "flashvsrplus", "label": "FlashVSR+ Turbo", "download_needed": False,
                 "parameters": [{"name": "multiplier"}]},
                {"id": "seedvr2", "label": "SeedVR2 3B", "download_needed": True,
                 "download_size_bytes": 123, "parameters": [{"name": "multiplier"}]},
            ]}
            with patch.object(service, "list_postprocesses", return_value=catalog), \
                 patch.object(service, "postprocess", return_value={"jobs": []}) as postprocess:
                service.enhance_quality({"path": image.name, "revision": revision})
                payload, kwargs = postprocess.call_args.args[0], postprocess.call_args.kwargs
                self.assertEqual(payload["process_id"], "flashvsrplus")
                self.assertEqual(payload["parameters"], {"multiplier": 1})
                self.assertEqual(kwargs["enhance"]["preset"], "realistic")
                self.assertEqual(kwargs["enhance"]["strength"], 100)
            session.list_loras.return_value = {"loras": [
                "MysticXXX-H3i-v1.safetensors", "minimax_h3_turbo_4step_pruned_comfyui.safetensors",
            ]}
            session.list_model_metadata.return_value = [
                {"model_type": "minimax_h3_image_pruned", "availability": {"status": "installed"}},
                {"model_type": "fibo2_edit_turbo", "availability": {"status": "missing"}},
            ]
            session.list_loras.reset_mock()
            with patch.object(service, "list_postprocesses", return_value={"image": catalog["image"][:1]}):
                eq_catalog = service.enhance_quality_catalog()
            called_lora_models = [c.args[0] for c in session.list_loras.call_args_list]
            self.assertEqual(called_lora_models, ["minimax_h3_image_pruned"])
            realistic_engines = {e["id"]: e for e in eq_catalog["presets"][0]["engines"]}
            self.assertEqual(realistic_engines["faithful"]["download_needed"], False)
            self.assertEqual(realistic_engines["cleanest"]["available"], False)
            self.assertEqual(realistic_engines["texture_fibo"]["download_needed"], True)
            with patch.object(service, "generate", return_value={"jobs": []}) as generate:
                service.enhance_quality({"path": image.name, "revision": revision,
                                         "preset": "realistic", "engine": "texture", "strength": 75})
                payload = generate.call_args.args[0]
                self.assertEqual(payload["model_type"], "minimax_h3_image_pruned")
                self.assertEqual(payload["task_name"], "AI Edit")
                self.assertEqual(len(payload["loras"]), 2)
                self.assertEqual(payload["advanced_overrides"], {"num_inference_steps": 4})
                self.assertEqual(payload["_enhance"]["strength"], 75)
                service.enhance_quality({"path": image.name, "revision": revision, "preset": "animation"})
                self.assertIn("line art", generate.call_args.args[0]["prompt"])
            with self.assertRaises(ValueError):
                service.enhance_quality({"path": image.name, "revision": revision, "strength": 5})
            # image_settings() round-trips enhance before postprocess.
            derived = Path(directory) / "photo_enh.png"
            Image.new("RGB", (16, 16)).save(derived)
            derived_rev = str(derived.stat().st_mtime_ns)
            service._save_sources(derived, {
                "task": "Enhance quality",
                "image_refs": [image.name],
                "enhance": {
                    "preset": "realistic", "preset_label": "Realistic",
                    "engine": "faithful", "engine_label": "Faithful & fast",
                    "strength": 75, "source": image.name,
                },
                "postprocess": {"process_id": "flashvsrplus", "label": "FlashVSR+ Turbo", "source": image.name},
            })
            restored = service.image_settings(derived.name, derived_rev)
            self.assertEqual(restored["kind"], "enhance")
            self.assertEqual(restored["preset"], "realistic")
            self.assertEqual(restored["engine"], "faithful")
            self.assertEqual(restored["strength"], 75)
            client = TestClient(create_app(service))
            self.assertEqual(client.post("/api/enhance-quality", json={
                "path": image.name, "revision": revision, "preset": "bogus",
            }).status_code, 422)


class StudioTests(TestCase):
    def test_pipeline_mixed_video_reuse_and_cancel(self):
        import time
        import threading
        from shared.tinyvae.media import encode_video
        from shared.utils.media_settings import read_media_settings, has_wangp_settings
        from postprocessing import catalog
        with TemporaryDirectory() as folder:
            root = Path(folder)
            svc = StudioService(session_override=self.session, outputs_dir_override=folder)
            image_def = self.session.get_model_def.return_value
            video_def = dict(metadata=dict(main_output=["video"], media_inputs={"image":{"start":True}}))
            self.session.get_model_def.side_effect = {"still":image_def, "movie":video_def}.get
            svc.list_catalog = lambda: {"models":[
                dict(model_type="still", media_type="image", capabilities=dict(text=True)),
                dict(model_type="movie", media_type="video", capabilities=dict(text=True, start_frame=True))]}
            proc = dict(id="large",type="spatial_upsampling",parameters=[])
            svc.list_postprocesses = lambda: dict(video=[proc])
            self.enterContext(patch.object(catalog,"find_processes",return_value=[proc]))
            self.enterContext(patch.object(catalog,"build_process_value",return_value="large2"))
            graph = dict(id="mixed", name="Mixed", nodes=[
                dict(id="motion",type="input.text",required=True),
                dict(id="still",type="t2i",local=dict(model_type="still",prompt="Lake",seed=42)),
                dict(id="movie",type="i2v",local=dict(model_type="movie",seed=43),
                     links=dict(image_start="still",prompt="motion")),
                dict(id="up",type="upscale",local=dict(process_id="large"),links=dict(media="movie")),
                dict(id="out",type="out.video",links=dict(media="up"))])
            calls, started, cancelled = [], threading.Event(), threading.Event()
            def submit(settings,callbacks):
                kind = settings["model_type"]
                calls.append(kind)
                path = root / settings["output_filename"]
                if kind == "still":
                    path = path.with_suffix(".png")
                    path.write_bytes(_png_bytes((96,64)))
                else:
                    path = path.with_suffix(".mp4")
                    frames = [Image.new("RGB",(96,64),c) for c in ("red","green","blue")]
                    path.write_bytes(encode_video(frames, 6, lambda:False).video)
                    path.with_suffix(".json").write_text(json.dumps(dict(type="WanGP", seed=43)))
                def result():
                    if settings.get("prompt")=="Stop":
                        started.set()
                        cancelled.wait(4)
                    return SimpleNamespace(success=True,generated_files=[str(path)])
                return SimpleNamespace(result=result,cancel=cancelled.set)
            self.session.submit_task.side_effect=submit
            def upscale(path,callbacks,**kw):
                self.assertEqual(Path(path).suffix,".mp4")
                # Native postprocessing derives its output name from the input.
                return submit(dict(model_type="up",output_filename=Path(path).stem+"_post"),callbacks)
            self.session.submit_media_postprocessing.side_effect=upscale
            def run(motion):
                job=svc.pipelines.command(dict(action="test",graph=graph,values=dict(motion=motion)))
                if motion=="Stop":
                    self.assertTrue(started.wait(4))
                    svc.cancel_job(job["id"])
                for _ in range(300):
                    status=svc.list_jobs()[0]
                    if status["status"] in ("done","cancelled","error"):
                        self.assertEqual(status["status"],"cancelled" if motion=="Stop" else "done", status)
                        return status
                    time.sleep(.02)
                self.fail("Pipeline timed out")
            result=run("Pan")
            self.assertTrue(has_wangp_settings(read_media_settings(result["outputs"][0],"video")))
            self.assertIn("image_start",self.session.submit_task.call_args.args[0])
            run("Pan")
            self.assertEqual(calls,["still","movie","up"])
            run("Tilt")
            self.assertEqual(calls,["still","movie","up","movie","up"])
            run("Stop")
            self.assertTrue(cancelled.is_set())
            self.assertEqual(calls[-1],"movie")
            graph["nodes"][2].update(type="t2v",links=dict(prompt="motion"))
            run("Move")
            self.assertNotIn("image_start",self.session.submit_task.call_args.args[0])
            self.assertEqual(calls.count("still"),1)

    def test_pipeline_phase2d_nested_pipelines(self):
        import copy
        import time
        from postprocessing import catalog
        with TemporaryDirectory() as folder:
            root = Path(folder)
            service = StudioService(session_override=self.session, outputs_dir_override=folder)
            img_def = dict(
                metadata=dict(model_type="img_m", main_output=["image"], media_inputs={}),
                image_outputs=True, no_lora=True, resolution_budget="1024x1024",
            )
            self.session.get_model_def.side_effect = lambda m: img_def
            service.list_catalog = lambda: {"models": [
                dict(model_type="img_m", media_type="image", availability=dict(status="available"),
                     capabilities=dict(text=True)),
            ]}
            proc = dict(type="spatial_upsampling", id="lanczos", parameters=[])
            service.list_postprocesses = lambda: dict(image=[proc], video=[])
            self.enterContext(patch.object(catalog, "find_processes", return_value=[proc]))
            self.enterContext(patch.object(catalog, "build_process_value", return_value="lanczos*2"))

            task_calls, post_calls = [], []
            def submit_task(settings, callbacks):
                task_calls.append(settings)
                out = root / (settings["output_filename"] + ".png")
                Image.new("RGB", (64, 64), (10, 40, 80)).save(out)
                return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(out)]))
            def submit_post(path, callbacks, **kw):
                post_calls.append(kw)
                out = root / (Path(path).stem + "_post.png")
                Image.new("RGB", (128, 128), (20, 80, 120)).save(out)
                return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(out)]))
            self.session.submit_task.side_effect = submit_task
            self.session.submit_media_postprocessing.side_effect = submit_post

            def run(action_data):
                job = service.pipelines.command(action_data)
                for _ in range(200):
                    cur = next(x for x in service.list_jobs() if x["id"] == job["id"])
                    if cur["status"] in ("done", "error", "cancelled"):
                        return cur
                    time.sleep(.02)
                self.fail("Pipeline timed out")

            # 1. Publish child pipeline B: input.image -> upscale -> out.image
            child_b = dict(id="child_b", name="Finisher", nodes=[
                dict(id="m", type="input.image", label="Image"),
                dict(id="up", type="upscale", local=dict(process_id="lanczos"), links=dict(media="m")),
                dict(id="out", type="out.image", links=dict(media="up")),
            ])
            service.pipelines.command(dict(action="publish", graph=child_b))

            # 2. Publish parent pipeline A: input.text -> t2i -> sub(child_b) -> out.image
            parent_a = dict(id="parent_a", name="Create & Finish", nodes=[
                dict(id="p", type="input.text", required=True),
                dict(id="gen", type="t2i", local=dict(model_type="img_m", seed=9), links=dict(prompt="p")),
                dict(id="sub", type="pipeline", label="Finisher", local=dict(pipeline_id="child_b"), links=dict(in_m="gen")),
                dict(id="out", type="out.image", links=dict(media="sub")),
            ])
            rec_a = service.pipelines.command(dict(action="publish", graph=parent_a))
            res = run(dict(action="run", id="parent_a", revision=rec_a["revision"], values={"p": "Mountain lake"}))
            self.assertEqual(res["status"], "done", res)
            self.assertEqual(len(task_calls), 1)
            self.assertEqual(len(post_calls), 1)
            self.assertEqual(task_calls[0]["prompt"], "Mountain lake")

            # Repeat unchanged -> both flattened steps reused!
            res2 = run(dict(action="run", id="parent_a", revision=rec_a["revision"], values={"p": "Mountain lake"}))
            self.assertEqual(res2["status"], "done", res2)
            self.assertEqual(len(task_calls), 1)
            self.assertEqual(len(post_calls), 1)

            # 3. Cycle rejection (A -> B -> A)
            bad_b = copy.deepcopy(child_b)
            bad_b["nodes"].append(dict(id="cyc", type="pipeline", local=dict(pipeline_id="parent_a")))
            bad_b["nodes"][1]["links"]["media"] = "cyc"
            with self.assertRaisesRegex(ValueError, "Circular sub-pipeline"):
                service.pipelines.command(dict(action="publish", graph=bad_b))

            # 4. Max depth (> 4) rejection
            prev_id = "child_b"
            for i in range(5):
                gid = f"lvl_{i}"
                g = dict(id=gid, name=gid, nodes=[
                    dict(id="m", type="input.image", label="Image"),
                    dict(id="s", type="pipeline", local=dict(pipeline_id=prev_id), links=dict(in_m="m")),
                    dict(id="out", type="out.image", links=dict(media="s")),
                ])
                if i < 4:
                    service.pipelines.command(dict(action="publish", graph=g))
                else:
                    with self.assertRaisesRegex(ValueError, "maximum depth"):
                        service.pipelines.command(dict(action="publish", graph=g))
                prev_id = gid

            # 5. Bundled export + self-contained import remaps subpipeline IDs cleanly.
            exported = service.pipelines.command(dict(action="export", id="parent_a"))
            self.assertIn("child_b", exported["subpipelines"])
            imported = service.pipelines.command(dict(action="import", envelope=exported))
            new_sub_id = next(n for n in imported["graph"]["nodes"] if n["type"] == "pipeline")["local"]["pipeline_id"]
            self.assertNotEqual(new_sub_id, "child_b")
            child_draft = next(r for r in service.pipelines.library() if r["id"] == new_sub_id)
            self.assertFalse(child_draft.get("published"))
            self.assertFalse(child_draft.get("enabled"))
            before = service.pipelines.library()
            with self.assertRaises(ValueError):
                service.pipelines.command(dict(action="import", envelope=dict(exported, graph=dict(exported["graph"], name=""))))
            self.assertEqual(before, service.pipelines.library())
            nested = next(n for n in exported["graph"]["nodes"] if n["type"] == "pipeline")
            nested["local"]["in_m"] = "studio_uploads/private.png"
            cleaned = service.pipelines.command(dict(action="import", envelope=exported))
            self.assertNotIn("private.png", str(cleaned))

    def test_pipeline_phase2c_rich_inputs_bypass_and_io(self):
        import time
        from postprocessing import catalog
        with TemporaryDirectory() as folder:
            root = Path(folder)
            service = StudioService(session_override=self.session, outputs_dir_override=folder)
            img_def = dict(
                metadata=dict(model_type="img_m", main_output=["image"], media_inputs={}),
                image_outputs=True, no_lora=True, resolution_budget="1024x1024",
            )
            self.session.get_model_def.side_effect = lambda m: img_def
            service.list_catalog = lambda: {"models": [
                dict(model_type="img_m", media_type="image", availability=dict(status="available"),
                     capabilities=dict(text=True)),
            ]}
            proc = dict(type="spatial_upsampling", id="lanczos", parameters=[])
            service.list_postprocesses = lambda: dict(image=[proc], video=[])
            self.enterContext(patch.object(catalog, "find_processes", return_value=[proc]))
            self.enterContext(patch.object(catalog, "build_process_value", return_value="lanczos*2"))

            src_fixed = root / "fixed.png"
            Image.new("RGB", (64, 64), (10, 20, 30)).save(src_fixed)

            task_calls, post_calls = [], []
            def submit_task(settings, callbacks):
                task_calls.append(settings)
                out = root / (settings["output_filename"] + ".png")
                Image.new("RGB", (64, 64), (40, 50, 60)).save(out)
                return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(out)]))
            def submit_post(path, callbacks, **kw):
                post_calls.append(kw)
                out = root / (Path(path).stem + "_post.png")
                Image.new("RGB", (128, 128), (90, 90, 90)).save(out)
                return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(out)]))
            self.session.submit_task.side_effect = submit_task
            self.session.submit_media_postprocessing.side_effect = submit_post

            def run(graph, values):
                job = service.pipelines.command(dict(action="test", graph=graph, values=values))
                for _ in range(200):
                    cur = next(x for x in service.list_jobs() if x["id"] == job["id"])
                    if cur["status"] in ("done", "error", "cancelled"):
                        return cur
                    time.sleep(.02)
                self.fail("Pipeline timed out")

            graph = dict(id="p2c", name="Rich Inputs", nodes=[
                dict(id="style", type="input.choice", local=dict(choices=["watercolor", "oil painting"], value="watercolor")),
                dict(id="do_up", type="input.toggle", local=dict(value=True)),
                dict(id="num", type="input.number", local=dict(min=1, max=10, step=1, value=4)),
                dict(id="fx", type="fixed.image", local=dict(value=src_fixed.name)),
                dict(id="gen", type="t2i", local=dict(model_type="img_m", seed=5), links=dict(prompt="style")),
                dict(id="up", type="upscale", local=dict(process_id="lanczos"), links=dict(media="gen", enabled="do_up")),
                dict(id="out", type="out.image", links=dict(media="up")),
            ])

            # 1. Choice validation rejects unlisted option; Number rejects out-of-range.
            with self.assertRaisesRegex(ValueError, "valid option"):
                service.pipelines.command(dict(action="test", graph=graph, values={"style": "neon"}))
            # Connect num to a reachable i2i node to verify runtime number validation and wiring.
            g_num = dict(id="p2c_num", name="Number Flow", nodes=[
                dict(id="fx", type="fixed.image", local=dict(value=src_fixed.name)),
                dict(id="num", type="input.number", local=dict(min=0.1, max=1.0, step=0.05, value=0.5)),
                dict(id="ed", type="i2i", local=dict(model_type="img_m", seed=1, prompt="Refine"),
                     links=dict(image_guide="fx", denoising_strength="num")),
                dict(id="out", type="out.image", links=dict(media="ed")),
            ])
            img_def["guide_custom_choices_image"] = {"choices": [["Denoise", "VG"]]}
            service.list_catalog = lambda: {"models": [
                dict(model_type="img_m", media_type="image", availability=dict(status="available"),
                     capabilities=dict(text=True, image_edit=True)),
            ]}
            with self.assertRaisesRegex(ValueError, "between 0.1 and 1.0"):
                service.pipelines.command(dict(action="test", graph=g_num, values={"num": 99}))

            # 2. Bypass upscale when do_up=False -> 0 postprocessor calls, step marked Skipped!
            res_skip = run(graph, {"style": "oil painting", "do_up": False})
            self.assertEqual(res_skip["status"], "done", res_skip)
            self.assertEqual(task_calls[0]["prompt"], "oil painting")
            self.assertEqual(len(post_calls), 0)
            self.assertEqual(res_skip["pipeline_steps"]["up"]["state"], "Skipped")

            # 3. Enable upscale when do_up=True -> postprocessor runs!
            res_on = run(graph, {"style": "oil painting", "do_up": True})
            self.assertEqual(res_on["status"], "done", res_on)
            self.assertEqual(len(post_calls), 1)

            # 4. Export strips local file paths; Import mints fresh ID and suggests replacement for missing model.
            exported = service.pipelines.command(dict(action="export", graph=graph))
            self.assertEqual(exported["format"], "wangp-studio-pipeline")
            self.assertEqual(exported["stripped_paths"], 1)
            fx_node = next(n for n in exported["graph"]["nodes"] if n["id"] == "fx")
            self.assertEqual(fx_node["local"]["value"], "")

            exported["graph"]["nodes"][4]["local"]["model_type"] = "missing_model_xyz"
            imported = service.pipelines.command(dict(action="import", envelope=exported))
            self.assertNotEqual(imported["graph"]["id"], graph["id"])
            self.assertEqual(imported["missing_models"], ["missing_model_xyz"])
            self.assertEqual(imported["remapped_suggestions"]["missing_model_xyz"], "img_m")

    def test_pipeline_phase2b_soundtrack_outpaint_prompt(self):
        import time
        from shared.tinyvae.media import encode_video
        with TemporaryDirectory() as folder:
            root = Path(folder)
            service = StudioService(session_override=self.session, outputs_dir_override=folder)
            clip = encode_video([Image.new("RGB", (96, 64), c) for c in ("red", "green")], 6, lambda: False)
            img_def = dict(
                metadata=dict(model_type="img_m", main_output=["image"], media_inputs={}),
                image_outputs=True, no_lora=True, resolution_budget="1024x1024", inpaint_support=True,
                video_guide_outpainting=[1, 2],
            )
            vid_def = dict(
                metadata=dict(model_type="vid_m", main_output=["video"], media_inputs={}),
                video_outputs=True, no_lora=True, resolution_budget="1024x1024",
            )
            self.session.get_model_def.side_effect = lambda m: vid_def if m == "vid_m" else img_def
            service.list_catalog = lambda: {"models": [
                dict(model_type="img_m", media_type="image", availability=dict(status="available"),
                     capabilities=dict(text=True, image_outpaint=True)),
                dict(model_type="vid_m", media_type="video", availability=dict(status="available"),
                     capabilities=dict(text=True)),
                dict(model_type="studio_mmaudio", media_type="audio", availability=dict(status="available"),
                     capabilities=dict(soundtrack=True)),
            ]}

            enhance_calls = []
            def fake_enhance(payload):
                enhance_calls.append(payload)
                return {"prompt": "Enhanced: " + payload["prompt"]}
            service.enhance = fake_enhance

            task_calls = []
            def submit_task(settings, callbacks):
                task_calls.append(settings)
                is_vid = settings.get("image_mode") != 1
                ext = ".mp4" if is_vid else ".png"
                out = root / (settings["output_filename"] + ext)
                if is_vid:
                    out.write_bytes(clip.video)
                else:
                    Image.new("RGB", (128, 128), (20, 40, 60)).save(out)
                return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(out)]))
            self.session.submit_task.side_effect = submit_task

            def run(graph, values=None, **options):
                job = service.pipelines.command(dict(action="test", graph=graph, values=values or {}, **options))
                for _ in range(200):
                    cur = next(x for x in service.list_jobs() if x["id"] == job["id"])
                    if cur["status"] in ("done", "error", "cancelled"):
                        return cur
                    time.sleep(.02)
                self.fail("Pipeline timed out")

            # 1. Prompt Enhancer text-step caching + Outpaint image
            g1 = dict(id="p2b_enh", name="Enhance Outpaint", nodes=[
                dict(id="p", type="input.text"),
                dict(id="ep", type="enhance_prompt", local=dict(mode="image", instruction="cinematic"), links=dict(prompt="p")),
                dict(id="merge", type="combine", local=dict(parts=["", "forest"]), links=dict(part0="ep")),
                dict(id="gen", type="t2i", local=dict(model_type="img_m", seed=11), links=dict(prompt="merge")),
                dict(id="op", type="outpaint", local=dict(model_type="img_m", seed=12, video_outpaint_mode="ratio", video_outpaint_ratio="16:9"),
                     links=dict(media="gen", prompt="ep")),
                dict(id="out", type="out.image", links=dict(media="op")),
            ])
            r1 = run(g1, {"p": "a cabin"})
            self.assertEqual(r1["status"], "done", r1)
            self.assertEqual(len(enhance_calls), 1)
            self.assertEqual(len(task_calls), 2)
            self.assertTrue(task_calls[0]["prompt"].startswith("Enhanced: a cabin"))
            self.assertTrue(task_calls[0]["prompt"].endswith("forest"))
            # Repeat unchanged -> text step AND both image steps reused!
            r2 = run(g1, {"p": "a cabin"})
            self.assertEqual(r2["status"], "done", r2)
            self.assertEqual(len(enhance_calls), 1)
            self.assertEqual(len(task_calls), 2)

            preview = run(g1, {"p": "a cabin"}, until="gen", force="gen")
            self.assertEqual(preview["status"], "done", preview)
            self.assertFalse(preview["outputs"])
            self.assertEqual(preview["pipeline_steps"]["ep"]["state"], "Reused")
            self.assertEqual(preview["pipeline_steps"]["gen"]["state"], "Completed")
            self.assertIn("seconds", preview["pipeline_steps"]["gen"])
            self.assertNotIn("op", preview["pipeline_steps"])
            self.assertEqual(len(task_calls), 3)

            # 2. Add Soundtrack with mocked SoundtrackJob
            g_snd = dict(id="p2b_snd", name="Soundtrack Flow", nodes=[
                dict(id="v", type="t2v", local=dict(model_type="vid_m", seed=1, prompt="Ocean")),
                dict(id="s", type="soundtrack", local=dict(model_type="studio_mmaudio", prompt="Waves", soundtrack_mode="mix", soundtrack_volume=40, seed=2),
                     links=dict(media="v")),
                dict(id="out", type="out.video", links=dict(media="s")),
            ])
            case = self
            class FakeSoundtrackJob:
                def __init__(self, session, rdir, jid, source, rev, meta, method, settings, cb, ffmpeg):
                    case.assertEqual(method, "mmaudio")
                    case.assertEqual(settings["soundtrack_mode"], "mix")
                    self.video = rdir / ("fake_snd_" + jid + ".mp4")
                    self.video.write_bytes(clip.video)
                    self.method = method
                    self.settings = settings
                def result(self):
                    return SimpleNamespace(success=True, generated_files=[str(self.video)], errors=[])
                def close(self):
                    self.video.unlink(missing_ok=True)
            with patch("plugins.studio.service._soundtrack_model", return_value=service.list_catalog()["models"][-1]), \
                 patch.object(service, "_probe_media_meta", return_value=dict(has_audio=True, dimensions="96x64", duration_s=2)), \
                 patch("plugins.studio.soundtrack.SoundtrackJob", FakeSoundtrackJob):
                rs = run(g_snd)
                self.assertEqual(rs["status"], "done", rs)
                self.assertTrue(Path(rs["outputs"][0]).is_file())
                # Unchanged repeat reuses soundtrack output
                rs2 = run(g_snd)
                self.assertEqual(rs2["status"], "done", rs2)
                self.assertEqual(rs2["outputs"], rs["outputs"])

    def test_pipeline_phase2a_media_and_edit_nodes(self):
        import time
        from postprocessing import catalog
        from shared.tinyvae.media import encode_video
        with TemporaryDirectory() as folder:
            root = Path(folder)
            service = StudioService(session_override=self.session, outputs_dir_override=folder)
            src_img = root / "src.png"
            ref_img = root / "ref.png"
            Image.new("RGB", (256, 256), (10, 20, 30)).save(src_img)
            Image.new("RGB", (256, 256), (80, 120, 160)).save(ref_img)
            # Encode a tiny real MP4 with red -> blue -> green frames for grab_frame.
            clip = encode_video([Image.new("RGB", (96, 64), c) for c in ("red", "blue", "green")], 6, lambda: False)
            src_vid = root / "clip.mp4"
            src_vid.write_bytes(clip.video)

            defs = {
                "matte_m": dict(
                    metadata=dict(model_type="matte_m", main_output=["image"], media_inputs={"image": {"reference": True}}),
                    image_outputs=True, matting=True, no_lora=True, resolution_budget="1024x1024",
                    image_ref_choices={"choices": [["Main", "KI"]]}, max_image_refs=1,
                ),
                "swap_m": dict(
                    metadata=dict(model_type="swap_m", main_output=["image"], media_inputs={"image": {"reference": True}}),
                    image_outputs=True, qwen21_variant="viggle_image_swap", no_lora=True, resolution_budget="1024x1024",
                    image_ref_choices={"choices": [["Main", "KI"], ["Ref", "I"]]}, max_image_refs=2,
                ),
                "style_m": dict(
                    metadata=dict(model_type="style_m", main_output=["image"], media_inputs={"image": {"reference": True}}),
                    image_outputs=True, no_lora=True, resolution_budget="1024x1024",
                    image_ref_choices={"choices": [["Main", "KI"], ["Ref", "I"]]}, max_image_refs=2,
                ),
                "up_m": dict(
                    metadata=dict(model_type="up_m", main_output=["image"], media_inputs={"image": {"reference": True}}),
                    image_outputs=True, no_lora=True, resolution_budget="1024x1024",
                    guide_custom_choices_image={"choices": [["Control", "V"]]},
                ),
            }
            self.session.get_model_def.side_effect = lambda m: defs.get(m, defs["style_m"])
            service.list_catalog = lambda: {"models": [
                dict(model_type="matte_m", media_type="image",
                     capabilities=dict(matting=True), editor=dict(kind="matte", route="KI", limit=1)),
                dict(model_type="swap_m", media_type="image",
                     capabilities=dict(character_swap=True), editor=dict(kind="swap", route="KI", limit=2)),
                dict(model_type="style_m", media_type="image",
                     capabilities=dict(style_transfer=True, ai_edit=True), editor=dict(kind="general", route="KI", limit=2)),
                dict(model_type="up_m", media_type="image",
                     capabilities=dict(ai_upscale=True)),
            ]}
            interp_proc = dict(type="temporal_upsampling", id="rife2x", parameters=[])
            service.list_postprocesses = lambda: dict(video=[interp_proc], image=[])
            self.enterContext(patch.object(catalog, "find_processes", return_value=[interp_proc]))
            self.enterContext(patch.object(catalog, "build_process_value", return_value="rife2x*2"))

            calls = []
            def submit_task(settings, callbacks):
                calls.append(("task", settings))
                out = root / (settings["output_filename"] + ".png")
                Image.new("RGB", (128, 128), (len(calls), 30, 40)).save(out)
                return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(out)]))

            def submit_post(path, callbacks, **kw):
                calls.append(("post", kw))
                out = root / (Path(path).stem + "_post.mp4")
                out.write_bytes(clip.video)
                return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(out)]))

            self.session.submit_task.side_effect = submit_task
            self.session.submit_media_postprocessing.side_effect = submit_post

            def run(graph, values=None, **options):
                job = service.pipelines.command(dict(action="test", graph=graph, values=values or {}, **options))
                for _ in range(200):
                    cur = next(x for x in service.list_jobs() if x["id"] == job["id"])
                    if cur["status"] in ("done", "error", "cancelled"):
                        return cur
                    time.sleep(.02)
                self.fail("Pipeline timed out")

            # 1. Remove Background -> Style Transfer -> AI Upscale
            g_img = dict(id="p2a_img", name="P2A Image", nodes=[
                dict(id="src", type="input.image"),
                dict(id="ref", type="input.image"),
                dict(id="bg", type="remove_bg", local=dict(model_type="matte_m", seed=1), links=dict(image_guide="src")),
                dict(id="st", type="style_transfer", local=dict(model_type="style_m", seed=2, prompt="Use @Image2"),
                     links=dict(image_guide="bg", ref0="ref")),
                dict(id="up", type="ai_upscale", local=dict(model_type="up_m", seed=3, upscale_scale=2, upscale_detail="faithful"),
                     links=dict(image_guide="st")),
                dict(id="out", type="out.image", links=dict(media="up")),
            ])
            res = run(g_img, {"src": src_img.name, "ref": ref_img.name})
            self.assertEqual(res["status"], "done", res)
            self.assertEqual(len(calls), 3)
            self.assertEqual(calls[0][1]["custom_settings"]["rgba"], "Enabled")
            self.assertIn("style of image 2", calls[1][1]["prompt"].lower())
            self.assertEqual(calls[2][1]["resolution"], "256x256")
            # Repeat unchanged -> all reused
            self.assertEqual(run(g_img, {"src": src_img.name, "ref": ref_img.name})["status"], "done")
            self.assertEqual(len(calls), 3)

            # 2. Character Swap validation + execution
            g_swap = dict(id="p2a_swap", name="Swap", nodes=[
                dict(id="src", type="input.image"),
                dict(id="sheet", type="input.image"),
                dict(id="sw", type="char_swap", local=dict(model_type="swap_m", seed=4, prompt="Replace hero with @Image2"),
                     links=dict(image_guide="src", ref0="sheet")),
                dict(id="out", type="out.image", links=dict(media="sw")),
            ])
            res_sw = run(g_swap, {"src": src_img.name, "sheet": ref_img.name})
            self.assertEqual(res_sw["status"], "done", res_sw)
            self.assertEqual(calls[-1][1]["sample_solver"], "viggle_v02")
            g_swap_bad = dict(g_swap, nodes=[*g_swap["nodes"][:2],
                dict(g_swap["nodes"][2], local=dict(model_type="swap_m", prompt="")), g_swap["nodes"][3]])
            with self.assertRaisesRegex(ValueError, "describe who to replace"):
                service.pipelines.command(dict(action="publish", graph=g_swap_bad))

            # 3. Frame Interpolation (temporal_upsampling)
            # Use a tiny fake t2v source node to produce video upstream of interpolate + grab_frame.
            vid_model = dict(
                metadata=dict(model_type="vid_m", main_output=["video"], media_inputs={}),
                video_outputs=True, no_lora=True, resolution_budget="1024x1024",
            )
            defs["vid_m"] = vid_model
            service.list_catalog = lambda: {"models": [
                dict(model_type="vid_m", media_type="video", capabilities=dict(text=True)),
            ]}
            def submit_vid(settings, callbacks):
                calls.append(("vid", settings))
                out = root / (settings["output_filename"] + ".mp4")
                out.write_bytes(clip.video)
                return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(out)]))
            self.session.submit_task.side_effect = submit_vid
            g_vid = dict(id="p2a_vid", name="Vid Interp", nodes=[
                dict(id="t", type="t2v", local=dict(model_type="vid_m", seed=5, prompt="Wave")),
                dict(id="fi", type="interpolate", local=dict(process_id="rife2x"), links=dict(media="t")),
                dict(id="out", type="out.video", links=dict(media="fi")),
            ])
            res_vid = run(g_vid)
            self.assertEqual(res_vid["status"], "done", res_vid)
            self.assertEqual(calls[-1][0], "post")
            self.assertEqual(calls[-1][1]["temporal_upsampling"], "rife2x*2")

            # 4. Grab Frame (real PyAV/ffmpeg decode -> PNG) + cache reuse
            g_gf = dict(id="p2a_gf", name="Grab", nodes=[
                dict(id="t", type="t2v", local=dict(model_type="vid_m", seed=5, prompt="Wave")),
                dict(id="gf", type="grab_frame", local=dict(position="last"), links=dict(media="t")),
                dict(id="out", type="out.image", links=dict(media="gf")),
            ])
            res_gf = run(g_gf)
            self.assertEqual(res_gf["status"], "done", res_gf)
            out_png = Path(res_gf["outputs"][0])
            self.assertTrue(out_png.is_file() and out_png.suffix == ".png")
            with Image.open(out_png) as img:
                self.assertEqual(img.size, (96, 64))
            # Check incompatible model rejected for grab_frame? grab_frame has no model; check invalid position.
            g_gf_bad = dict(g_gf, nodes=[g_gf["nodes"][0],
                dict(g_gf["nodes"][1], local=dict(position="middle")), g_gf["nodes"][2]])
            with self.assertRaisesRegex(ValueError, "frame position"):
                service.pipelines.command(dict(action="publish", graph=g_gf_bad))

    def test_pipeline_ai_edit_node(self):
        import time
        with TemporaryDirectory() as folder:
            root = Path(folder)
            service = StudioService(session_override=self.session, outputs_dir_override=folder)
            self.session.get_model_def.return_value.update(
                image_outputs=True,
                resolution_budget="1024x1024",
                image_ref_choices={"choices": [["Main", "KI"], ["Reference", "I"]]},
                max_image_refs=2,
            )
            self.session.get_model_def.return_value["metadata"]["media_inputs"] = {"image": {"reference": True}}
            service.list_catalog = lambda: {"models": [
                dict(model_type="editor", media_type="image",
                     capabilities=dict(ai_edit=True, negative=True),
                     editor=dict(kind="general", route="KI", limit=2, limit_verified=True)),
                dict(model_type="plain", media_type="image",
                     capabilities=dict(text=True, image_edit=True, ai_edit=False, negative=True)),
            ]}
            original = root / "orig.png"
            ref = root / "ref.png"
            Image.new("RGB", (256, 256), (10, 20, 30)).save(original)
            Image.new("RGB", (128, 128), (40, 50, 60)).save(ref)

            def make_graph(**overrides):
                node = dict(
                    id="edit", type="ai_edit", refs=1,
                    local=dict(model_type="editor", seed=7, edit_size="model",
                               prompt="Edit @Image1 with style of @Image2",
                               image_edit_mode="VG", denoising_strength=0.4),
                    links=dict(image_guide="src", ref0="ref_in"),
                )
                node.update(overrides)
                return dict(id="aiedit", name="AI Edit Flow", nodes=[
                    dict(id="src", type="input.image", required=True),
                    dict(id="ref_in", type="input.image", required=True),
                    node,
                    dict(id="out", type="out.image", links=dict(media="edit")),
                ])

            # Validation rejects missing prompt, invalid edit_size, unconnected ref, non-ai_edit model, and >limit refs.
            bad_prompt = make_graph()
            bad_prompt["nodes"][2]["local"]["prompt"] = "  "
            with self.assertRaisesRegex(ValueError, "AI Edit — describe the change"):
                service.pipelines.command(dict(action="publish", graph=bad_prompt))

            bad_size = make_graph()
            bad_size["nodes"][2]["local"]["edit_size"] = "huge"
            with self.assertRaisesRegex(ValueError, "Choose an AI Edit canvas"):
                service.pipelines.command(dict(action="publish", graph=bad_size))

            bad_ref = make_graph()
            del bad_ref["nodes"][2]["links"]["ref0"]
            with self.assertRaisesRegex(ValueError, "connect or remove reference 1"):
                service.pipelines.command(dict(action="publish", graph=bad_ref))

            bad_model = make_graph()
            bad_model["nodes"][2]["local"]["model_type"] = "plain"
            with self.assertRaisesRegex(ValueError, "incompatible model"):
                service.pipelines.command(dict(action="publish", graph=bad_model))

            too_many_refs = make_graph()
            too_many_refs["nodes"][2]["refs"] = 2
            too_many_refs["nodes"][2]["links"]["ref1"] = "ref_in"
            with self.assertRaisesRegex(ValueError, "accepts 2 images including the original"):
                service.pipelines.command(dict(action="publish", graph=too_many_refs))

            bad_ref_type = make_graph()
            bad_ref_type["nodes"][2]["refs"] = True
            with self.assertRaisesRegex(ValueError, "Invalid node label or reference count"):
                service.pipelines.command(dict(action="publish", graph=bad_ref_type))

            # Run valid AI Edit pipeline and verify payload/settings, reuse, and invalidation.
            calls = []
            def submit(settings, callbacks):
                calls.append(settings)
                path = root / (settings["output_filename"] + ".png")
                Image.new("RGB", (1024, 1024), (len(calls), 10, 20)).save(path)
                return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(path)]))
            self.session.submit_task.side_effect = submit

            def run(action_graph, values):
                job = service.pipelines.command(dict(action="test", graph=action_graph, values=values))
                for _ in range(200):
                    current = next(x for x in service.list_jobs() if x["id"] == job["id"])
                    if current["status"] in ("done", "error", "cancelled"):
                        return current
                    time.sleep(.02)
                self.fail("AI Edit pipeline did not finish")

            graph = make_graph()
            values = {"src": original.name, "ref_in": ref.name}
            first = run(graph, values)
            self.assertEqual(first["status"], "done", first)
            self.assertEqual(len(calls), 1)
            q = calls[0]
            self.assertEqual(q["video_prompt_type"], "KI")
            self.assertEqual([Path(p).name for p in q["image_refs"]], ["orig.png", "ref.png"])
            self.assertEqual(q["prompt"], "Edit image 1 with style of image 2")
            self.assertEqual(q["resolution"], "1024x1024")
            self.assertNotIn("image_edit_mode", q)

            # Unchanged repeat reuses the cached step.
            second = run(graph, values)
            self.assertEqual(second["status"], "done", second)
            self.assertEqual(len(calls), 1)

            # Changing edit_size invalidates the cache and submits with source size.
            graph_source = make_graph()
            graph_source["nodes"][2]["local"]["edit_size"] = "source"
            third = run(graph_source, values)
            self.assertEqual(third["status"], "done", third)
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[1]["resolution"], "256x256")

            # Changing reference bytes invalidates the cache even with the same edit_size.
            Image.new("RGB", (128, 128), (200, 100, 50)).save(ref)
            fourth = run(graph_source, values)
            self.assertEqual(fourth["status"], "done", fourth)
            self.assertEqual(len(calls), 3)

    def test_pipeline_run_reuse_restore_and_retry(self):
        import time
        with TemporaryDirectory() as folder:
            root = Path(folder)
            service = StudioService(session_override=self.session, outputs_dir_override=folder)
            service.list_catalog = lambda: {"models":[dict(model_type="demo", media_type="image",
                capabilities=dict(text=True, image_edit=True, negative=True))]}
            self.session.get_model_def.return_value.update(image_outputs=True,
                guide_custom_choices_image={"choices":[["Control","V"]]})
            graph = dict(id="flow", name="Test", nodes=[
                dict(id="text", type="input.text", required=True),
                dict(id="merge", type="combine", local=dict(parts=["Keep face.", ""]), links={"part1":"text"}),
                dict(id="first", type="t2i", local=dict(seed=0, model_type="demo"), links=dict(prompt="merge")),
                dict(id="second", type="i2i", local=dict(seed=8, model_type="demo", prompt="Details",
                    image_edit_mode="V"), links=dict(image_guide="first")),
                dict(id="end", type="out.image", links=dict(media="second"))])
            calls = []
            def submit(settings, callbacks):
                calls.append(settings)
                path = root / (settings["output_filename"] + ".png")
                Image.new("RGB", (80,80), (len(calls),0,0)).save(path)
                result = SimpleNamespace(success=len(calls)!=2, errors=["failed"], generated_files=[str(path)])
                return SimpleNamespace(result=lambda:result)
            self.session.submit_task.side_effect = submit
            def run(**data):
                job = service.pipelines.command(data)
                for _ in range(200):
                    current = next(x for x in service.list_jobs() if x["id"] == job["id"])
                    if current["status"] in ("done","error","cancelled"):
                        return current
                    time.sleep(.02)
                self.fail("Pipeline did not finish")
            record = service.pipelines.command(dict(action="publish",graph=graph))
            args = dict(action="run",id="flow",revision=record["revision"],values={"text":"Sunset"})
            first = run(**args)
            self.assertTrue(first["retryable"], first)
            self.assertEqual(len(calls),2,first)
            self.assertEqual(calls[0]["prompt"],"Keep face. Sunset")
            self.assertFalse(service.list_gallery())
            second = run(action="retry",job=first["id"])
            self.assertEqual(second["status"], "done", second)
            self.assertEqual(len(calls),3)
            self.assertEqual(run(**args)["status"],"done")
            self.assertEqual(len(calls),3)
            items = service.list_gallery()
            self.assertEqual(len(items),1)
            restored = service.image_settings(items[0]["name"], items[0]["revision"])
            self.assertEqual(restored["recipe"]["values"],args["values"])
            args["values"]["text"] = "Dusk"
            self.assertEqual(run(**args)["status"],"done")
            self.assertEqual(len(calls),5)
            graph["nodes"][2]["links"]["prompt"]="second"
            with self.assertRaisesRegex(ValueError,"Circular"):
                service.pipelines.command(dict(action="publish", graph=graph))

    def test_pipeline_native_upscale_names(self):
        import time
        from postprocessing import catalog
        from shared.utils.media_settings import read_media_settings
        with TemporaryDirectory() as folder:
            root = Path(folder)
            service = StudioService(session_override=self.session, outputs_dir_override=folder)
            service.list_catalog = lambda: {"models":[]}
            proc = dict(type="spatial_upsampling", id="lanczos", parameters=[])
            service.list_postprocesses = lambda: dict(image=[proc])
            self.enterContext(patch.object(catalog,"find_processes",return_value=[proc]))
            self.enterContext(patch.object(catalog,"build_process_value",return_value="lanczos*2"))
            original = root / "portrait.jpg"
            Image.new("RGB",(96,64),"red").save(original)
            before = original.read_bytes()
            existing = root / "portrait_post.jpg"
            existing.write_bytes(before)
            graph = dict(id="enlarge",name="Enlarge",nodes=[
                dict(id="src",type="input.image"),
                dict(id="up",type="upscale",local=dict(process_id="lanczos"),links=dict(media="src")),
                dict(id="out",type="out.image",links=dict(media="up"))])
            sources = []
            def upscale(path,callbacks,**kw):
                sources.append(Path(path))
                def result():
                    self.assertEqual(sources[-1].read_bytes(),before)
                    dest = root / (sources[-1].stem+"_post(2).jpg")
                    Image.new("RGB",(192,128),"blue").save(dest)
                    dest.with_suffix(".json").write_text(json.dumps(dict(type="WanGP",spatial_upsampling="lanczos*2")))
                    return SimpleNamespace(success=True,generated_files=[str(dest)])
                return SimpleNamespace(result=result)
            self.session.submit_media_postprocessing.side_effect=upscale
            def run():
                job = service.pipelines.command(dict(action="test",graph=graph,values={"src":original.name}))
                for _ in range(250):
                    latest = next(j for j in service.list_jobs() if j["id"]==job["id"])
                    if latest["status"] in ("done","error"):
                        return latest
                    time.sleep(.02)
                self.fail("Upscale timed out")
            result = run()
            self.assertEqual(result["status"],"done",result)
            final = Path(result["outputs"][0])
            self.assertEqual(read_media_settings(str(final),"image")["spatial_upsampling"],"lanczos*2")
            self.assertEqual(run()["outputs"], [str(final)])
            self.assertEqual(len(sources),1)
            self.assertFalse(sources[0].exists())
            self.assertEqual({m["name"] for m in service.list_gallery()}, {original.name,existing.name,final.name})
            self.assertEqual(original.read_bytes(),before)
            self.assertEqual(existing.read_bytes(),before)
            graph["id"]="wrong"
            self.session.submit_media_postprocessing.side_effect=lambda *a,**k:SimpleNamespace(
                result=lambda:SimpleNamespace(success=True,generated_files=[str(existing)]))
            self.assertIn("Unexpected native output location",run()["error"])
            self.assertEqual(existing.read_bytes(),before)

    def test_pipeline_handoff(self):
        from plugins.studio.pipelines import prepare_step, submit_step, discard_step
        from postprocessing import catalog
        import uuid
        with TemporaryDirectory() as folder:
            root = Path(folder)
            service = StudioService(session_override=self.session, outputs_dir_override=folder)
            self.session.get_model_def.return_value.update(image_outputs=True,
                guide_custom_choices_image={"choices": [["Control", "V"]]})
            prefix = "studioPipe_" + uuid.uuid4().hex
            src = root / (prefix + ".png")
            src.write_bytes(_png_bytes())
            (root / "other.png").write_bytes(_png_bytes())
            clip = root / ("studioPipe_" + uuid.uuid4().hex + ".mp4")
            clip.write_bytes(b"isolated media reference")
            self.assertEqual([m["path"] for m in service.list_gallery()], ["other.png"])
            payload = dict(task_name="Image to image", model_type="demo", image_edit_mode="V",
                           attachments={"image_guide":src.name})
            results = [prepare_step(service, {"type":"i2i"}, dict(payload, seed=x, prompt=str(x)),
                                    self.session)[0] for x in (12, 13, 12)]
            self.assertEqual(results[0], results[2])
            self.assertNotEqual(results[0], results[1])
            self.assertEqual(results[0]["image_guide"], str(src))
            proc = dict(type="spatial_upsampling", id="large", parameters=[])
            with patch.object(catalog, "find_processes", return_value=[proc]), patch.object(
                    catalog, "build_process_value", return_value="large2"):
                for media in (src, clip):
                    prepared = prepare_step(service, {"type":"upscale"},
                                            dict(media=media.name, process_id="large"), self.session)
                    submit_step(self.session, prepared, "next", None)
                    call = self.session.submit_media_postprocessing.call_args
                    self.assertEqual(call.args[0], str(media))
                    self.assertEqual(call.kwargs["spatial_upsampling"], "large2")
            discard_step(root, prefix)
            self.assertFalse(src.exists())
            self.assertTrue(clip.exists() and (root / "other.png").exists())

    def setUp(self):
        self.session = Mock()
        self.session.get_model_def.return_value = {
            "metadata": {"main_output": ["image"]}, "lock_inference_steps": True, "no_lora": True,
        }
        self.session.get_default_settings.return_value = {
            "num_inference_steps": 8, "guidance2_scale": 3, "sample_solver": "",
            "guidance_scale": 1, "custom_settings": {"style": "plain"},
            "batch_size": 2, "repeat_generation": 4,
        }
        self.session.prepare_settings_for_export.side_effect = lambda settings: dict(settings, type="WanGP")
        self.session.get_model_settings.return_value = {"content": {"repeat_generation": 4, "batch_size": 3}}
        self.session.merge_settings_with_defaults.side_effect = lambda settings: {
            **self.session.get_default_settings.return_value, **settings,
        }
        self.service = StudioService(session_override=self.session)

    @patch("plugins.studio.service.threading.Thread")
    def test_batch_and_preview(self, thread):
        result = self.service.generate({
            "model_type": "example", "seed": 42, "batch_size": 2, "preset_id": "example",
            "image_controls": {"repeat_generation": 4, "batch_size": 4},
        })
        self.assertEqual([j["seed"] for j in result["jobs"]], [42, 43])
        calls = self.session.submit_task.call_args_list
        self.assertEqual([(c.args[0]["seed"], c.args[0]["batch_size"], c.args[0]["repeat_generation"])
                          for c in calls], [(42, 1, 1), (43, 1, 1)])
        preview = calls[0].kwargs["callbacks"].on_preview
        job = result["jobs"][0]["id"]
        preview(None)
        preview(SimpleNamespace(image=object()))
        broken = Mock()
        broken.convert.side_effect = ValueError("invalid frame")
        with self.assertLogs("plugins.studio.service", "WARNING"):
            preview(SimpleNamespace(image=broken))
        update = SimpleNamespace(image=Image.new("RGB", (8, 8)))
        preview(update)
        self.assertTrue(self.service._previews.pop(job)["image"].startswith("data:image/jpeg;base64,"))
        del self.service._jobs[job]
        preview(update)
        self.assertNotIn(job, self.service._previews)

    def test_schema_and_overrides_agree(self):
        fields = self.service.model_schema("example")["fields"]
        self.assertEqual({field["key"] for field in fields}, {"style", "guidance_scale"})
        for key in ("num_inference_steps", "guidance2_scale", "sample_solver"):
            with self.assertRaisesRegex(ValueError, "Unsupported setting"):
                self.service._prepare_settings(self.session, {"model_type": "example", "advanced_overrides": {key: 1}})
        settings, _, _ = self.service._prepare_settings(self.session, {
            "model_type": "example", "advanced_overrides": {"style": "ink", "guidance_scale": 2},
        })
        self.assertEqual(settings["guidance_scale"], 2)
        self.assertEqual(settings["custom_settings"]["style"], "ink")

    def test_startup(self):
        plugin = Mock()
        plugin.deepy.web_session.side_effect = RuntimeError("not attached")
        client = TestClient(create_app(StudioService(plugin)))
        for response in (client.get("/api/catalog"), client.get("/api/models/example"),
                         client.post("/api/generate", json={"model_type": "example"})):
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.headers["Retry-After"], "2")
        plugin.deepy.web_session.side_effect = None
        plugin.deepy.web_session.return_value = self.session
        self.assertEqual(client.get("/api/models/example").status_code, 200)

    def test_restore_references_and_wrong_slot(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            result = Path(directory) / "result.png"
            Image.new("RGB", (8, 8)).save(result)
            source = service.upload_attachment("ref.PNG", result.read_bytes())
            result.with_suffix(".json").write_text(json.dumps({
                "type": "WanGP", "model_type": "example", "batch_size": 3, "repeat_generation": 4,
                "image_refs": [source["path"], "missing.png"],
            }), encoding="utf8")
            request = {"path": result.name, "revision": str(result.stat().st_mtime_ns)}
            client = TestClient(create_app(service))
            response = client.post("/api/gallery/settings", json=request)
            self.assertEqual(response.status_code, 200, response.text)
            restored = response.json()
            self.assertFalse({"batch_size", "repeat_generation"} & restored["controls"].keys())
            refs = restored["attachments"]["image_refs"]
            self.assertEqual(refs[0]["path"], source["path"])
            self.assertEqual(refs[1], {"name": "missing.png", "missing": True})
            self.session.get_model_def.return_value["inpaint_support"] = True
            wrong = service.upload_attachment("track.flac", b"test")
            with self.assertRaisesRegex(ValueError, "Wrong file type for image_mask"):
                service._prepare_settings(self.session, {"model_type": "example", "attachments": {
                    "image_guide": source["path"], "image_mask": wrong["path"],
                }})
            plugin = Mock()
            plugin.deepy.web_session.side_effect = RuntimeError("not attached")
            offline = TestClient(create_app(StudioService(plugin, outputs_dir_override=directory)))
            self.assertEqual(offline.post("/api/gallery/settings", json=request).status_code, 503)


    def test_accelerator_settings_and_creative_loras(self):
        self.session.get_model_def.return_value = {"metadata": {"main_output": ["video"]}}
        self.session.get_default_settings.return_value = {"num_inference_steps": 30, "guidance_scale": 6}
        self.session.list_loras.return_value = {"loras": ["turbo.safetensors", "art.safetensors"]}
        key = "accelerator_profile:demo/Turbo 4 Steps.json"
        profile = {"activated_loras": ["https://example.org/turbo.safetensors"],
                   "loras_multipliers": "0.9", "num_inference_steps": 4, "guidance_scale": 1,
                   "merge_loras": "merge before"}
        def get_settings(model, setting_id=None, **kwargs):
            return {"content": profile} if setting_id else {"settings": [{"id": key, "type": "accelerator profile"}]}
        self.session.get_model_settings.side_effect = get_settings
        entry, = self.service.model_schema("example")["presets"]
        self.assertEqual(entry["name"], "Turbo 4 Steps")
        self.assertEqual(entry["files"][0]["status"], "installed")
        payload = {"model_type": "example", "preset_id": key, "preset_revision": entry["revision"],
                   "loras": ["turbo.safetensors", {"file": "art.safetensors", "multiplier": .4}],
                   "advanced_overrides": {"guidance_scale": 6}}
        settings, _, _ = self.service._prepare_settings(self.session, payload)
        self.assertNotIn("merge_loras", settings)
        self.assertEqual(settings_error(settings), "")
        self.assertEqual(settings["activated_loras"], [profile["activated_loras"][0], "art.safetensors"])
        self.assertEqual(settings["loras_multipliers"], "0.9 0.4")
        self.assertEqual(settings["guidance_scale"], 6)
        self.assertEqual(settings["num_inference_steps"], 4)
        profile["num_inference_steps"] = 8
        with self.assertRaisesRegex(ValueError, "preset changed"):
            self.service._prepare_settings(self.session, payload)

    @patch("plugins.studio.service.threading.Thread")
    def test_grouped_preset_accepts_creative_loras(self, _thread):
        self.session.get_model_def.return_value["no_lora"] = False
        self.session.list_loras.return_value = {"loras": ["turbo.safetensors", "art.safetensors", "ink.safetensors"]}
        turbo = "https://example.org/turbo.safetensors"
        for files, raw, expected, initial in [
            ([turbo], "0.5,0|", "0.5,0|0.4 -0.2", [0.5]),
            ([turbo, "base.safetensors"], "# high | low\n1;0|0;1", "1;0|0;1 0.4 -0.2", [1, 0]),
            ([turbo, "base.safetensors"], "0.8|", "0.8|1 0.4 -0.2", [0.8, 1]),
            ([], "|", "|0.4 -0.2", []),
        ]:
            with self.subTest(raw=raw):
                profile = {"activated_loras": files.copy(), "loras_multipliers": raw}
                self.session.get_model_settings.return_value = {"content": profile}
                self.service.generate({
                    "model_type": "example", "preset_id": "preset:Grouped.json",
                    "loras": (["turbo.safetensors"] if files else []) + [
                        {"file": "art.safetensors", "multiplier": 0.4},
                        {"file": "ink.safetensors", "multiplier": -0.2},
                    ],
                })
                queued = self.session.submit_task.call_args.args[0]
                self.assertEqual(queued["activated_loras"], files + ["art.safetensors", "ink.safetensors"])
                self.assertEqual(queued["loras_multipliers"], expected)
                strengths, _, error = parse_loras_multipliers(queued["loras_multipliers"], len(files) + 2, 8)
                self.assertEqual(error, "")
                self.assertEqual(strengths, initial + [0.4, -0.2])
                self.assertEqual(profile, {"activated_loras": files, "loras_multipliers": raw})

    def test_preset_lora_removal_and_scheduled_gain(self):
        self.session.get_model_def.return_value["no_lora"] = False
        self.session.list_loras.return_value = {"loras": []}
        self.session.get_model_settings.return_value = {"content": {
            "activated_loras": ["a", "b", "c"], "loras_multipliers": "1 0;1|0.4"}}
        payload = {"model_type": "example", "preset_id": "preset:Demo",
                   "preset_lora_edits": [{"index": 0, "file": "a", "removed": True},
                                         {"index": 1, "file": "b", "strength": 0.5}]}
        settings, _, _ = self.service._prepare_settings(self.session, payload)
        self.assertEqual(settings["activated_loras"], ["b", "c"])
        self.assertEqual(settings["loras_multipliers"], "0.0;0.5|0.4")
        payload["preset_lora_edits"][1]["file"] = "wrong"
        with self.assertRaisesRegex(ValueError, "Preset LoRAs changed"):
            self.service._prepare_settings(self.session, payload)

    def test_profile_refresh_and_missing_files(self):
        self.session.get_model_def.return_value["no_lora"] = False
        self.session.list_loras.return_value = {"loras": []}
        profiles = {"preset:Demo.json": {"activated_loras": ["https://example.org/a.safetensors","b.safetensors"]},
                    "user_settings:Other.json": {"model_type": "other"}}
        def get_settings(model, setting_id=None, **kwargs):
            if setting_id:
                return {"content": profiles[setting_id]}
            return {"settings": [{"id": k, "type": "preset"} for k in profiles]}
        self.session.get_model_settings.side_effect = get_settings
        entry, = self.service.model_schema("example")["presets"]
        self.assertEqual([f["status"] for f in entry["files"]], ["download","missing"])
        profiles["preset:New.json"] = {"custom_settings": {"style": "ink"}}
        updated = self.service.model_schema("example")["presets"]
        self.assertEqual(updated[-1]["values"]["style"], "ink")

    def test_last_frame_uses_terminal_image(self):
        with TemporaryDirectory() as directory:
            service = StudioService(outputs_dir_override=directory)
            try:
                ffmpeg = service._ffmpeg_bin()
            except RuntimeError as error:
                self.skipTest(str(error))
            clip = Path(directory) / "last.mkv"
            # Only the last frame is blue. Seeking near the end alone returns red.
            subprocess.run([ffmpeg, "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                            "-s", "32x32", "-r", "10", "-i", "-", "-c:v", "ffv1", str(clip)],
                           input=(bytes([255, 0, 0]) * (19*32*32) + bytes([0, 0, 255]) * (32*32)),
                           capture_output=True, check=True)
            frame = service.extract_last_frame(clip.name, str(clip.stat().st_mtime_ns))
            with Image.open(service.resolve_safe_file(frame["path"])) as image:
                self.assertEqual(image.convert("RGB").getpixel((0, 0)), (0, 0, 255))

    def test_exact_video_restore_and_duration_edit(self):
        self.session.get_model_def.return_value = {
            "metadata": {"main_output": ["video"]}, "fps": 30, "frames_steps": 1,
        }
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            self.session.submit_task.return_value.result.return_value = SimpleNamespace(success=True)
            client = TestClient(create_app(service))
            clip = Path(directory) / "test.mp4"
            clip.touch()
            raw = dict(type="WanGP", model_type="example", resolution="1024x576", video_length=61)
            with patch("plugins.studio.service.read_media_settings", return_value=raw):
                saved = service.media_settings(clip.name, str(clip.stat().st_mtime_ns))
            self.assertEqual(saved["video_length"], 61)
            payload = dict(model_type="example", video_length=saved["video_length"],
                           duration_s=saved["duration_s"], resolution_tier=saved["resolution"])
            self.assertEqual(client.post("/api/generate", json=payload).status_code, 200)
            settings = self.session.submit_task.call_args.args[0]
            self.assertEqual((settings["resolution"], settings["video_length"]), ("1024x576", 61))
            del payload["video_length"]
            payload["duration_s"] = 3
            self.assertEqual(client.post("/api/generate", json=payload).status_code, 200)
            self.assertEqual(self.session.submit_task.call_args.args[0]["video_length"], 90)

    def test_reference_relink_preserves_other_sources(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            client = TestClient(create_app(service))
            root = Path(directory)
            (root / "ref.png").touch()
            (root / "sound.wav").touch()
            for kind, ext, task in (("3d", "glb", "Image to 3D"), ("video", "mp4", "Reference to video"),
                                    ("image", "png", "Edit with references")):
                with self.subTest(kind=kind):
                    self.session.get_model_def.return_value = {"metadata": {"main_output": [kind]}}
                    path = root / ("output." + ext)
                    path.touch()
                    request = dict(path=path.name, revision=str(path.stat().st_mtime_ns))
                    inputs = {"image_refs": ["lost.png"]}
                    if kind == "video":
                        inputs["audio_guide"] = "sound.wav"
                    service._jobs["job"] = {}
                    handle = Mock(cancel_requested=False)
                    handle.result.return_value = SimpleNamespace(success=True, generated_files=[str(path)])
                    service._watch_job("job", handle, inputs)
                    raw = dict(type="WanGP", model_type="example")
                    with patch("plugins.studio.service.read_media_settings", return_value=raw):
                        saved = client.post("/api/gallery/settings", json=request).json()
                        self.assertEqual(saved["task"], task)
                        self.assertTrue(saved["attachments"]["image_refs"][0]["missing"])
                        linked = client.post("/api/gallery/link", json={**request, "references": ["ref.png"]})
                        self.assertEqual(linked.status_code, 200, linked.text)
                        after = client.post("/api/gallery/settings", json=request).json()["attachments"]
                        self.assertEqual(after["image_refs"][0]["path"], "ref.png")
                        if kind == "video":
                            self.assertEqual(after["audio_guide"]["path"], "sound.wav")

    def test_postprocess_image_references(self):
        from postprocessing import catalog
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            source = Path(directory) / "video.mp4"
            source.touch()
            ref = service.upload_attachment("face.png", _png_bytes())
            process = {"id": "example", "type": catalog.PROCESS_TYPE_SPATIAL_UPSAMPLING,
                       "parameters": [{"name": "reference_images", "component": "images",
                                       "type": "array", "media_type": "image"}]}
            payload = dict(path=source.name, revision=str(source.stat().st_mtime_ns),
                           process_id="example", parameters={"reference_images": [ref["path"]]})
            with patch.object(catalog, "find_processes", return_value=[process]), \
                 patch.object(catalog, "build_process_value", return_value="example"), \
                 patch("plugins.studio.service.threading.Thread"):
                service.postprocess(payload)
                kwargs = self.session.submit_media_postprocessing.call_args.kwargs
                self.assertEqual(kwargs["postprocessing_reference_images"], [ref["abs_path"]])
                for invalid in ([source.name], [], [42], ["../outside.png"]):
                    payload["parameters"]["reference_images"] = invalid
                    with self.assertRaises((ValueError, PermissionError)):
                        service.postprocess(payload)

    def test_video_extend_settings_and_restore(self):
        self.session.get_model_def.return_value = {
            "metadata": {"main_output": ["video"], "media_inputs": {"video": {"continue": True}}},
            "image_prompt_types_allowed": "TSEVL",
        }
        self.session.get_default_settings.return_value = {"keep_frames_video_source": ""}
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            src = service.upload_attachment("clip.mp4", b"video")
            settings, _, _ = service._prepare_settings(self.session, {
                "model_type": "example",
                "task_name": "Extend a video",
                "keep_frames_video_source": 24,
                "attachments": {"video_source": src["path"]},
            })
            self.assertEqual(settings["video_source"], src["abs_path"])
            self.assertEqual(settings["keep_frames_video_source"], "24")
            self.assertEqual(settings["image_prompt_type"], "V")
            out = Path(directory) / "extended.mp4"
            out.touch()
            raw = {
                "type": "WanGP", "model_type": "example", "video_source": src["abs_path"],
                "image_prompt_type": "V", "keep_frames_video_source": "24",
            }
            with patch("plugins.studio.service.read_media_settings", return_value=raw):
                saved = service.media_settings(out.name, str(out.stat().st_mtime_ns))
            self.assertEqual(saved["task"], "Extend a video")
            self.assertEqual(saved["keep_frames_video_source"], 24)
            self.assertEqual(saved["attachments"]["video_source"]["path"], src["path"])

    def test_video_outpaint_ltx_minimax_and_fasth3_rejection(self):
        from plugins.studio.service import _capabilities_for
        ltx_def = {
            "metadata": {"main_output": ["video"], "media_inputs": {"video": {"control": True}}},
            "video_guide_outpainting": [0, 1],
            "guide_custom_choices": {"choices": [["LTX2 Control", "VG"]]},
        }
        h3_def = {
            "metadata": {"main_output": ["video"], "media_inputs": {"video": {"control": True}}},
            "video_guide_outpainting": [0],
            "guide_custom_choices": {"choices": [["In-Context Guide", "VU"], ["V2V Edit", "GV"]]},
        }
        fasth3_def = {**h3_def, "fasth3": True}
        self.assertTrue(_capabilities_for(ltx_def, ltx_def["metadata"])["video_outpaint"])
        self.assertTrue(_capabilities_for(h3_def, h3_def["metadata"])["video_outpaint"])
        self.assertFalse(_capabilities_for(fasth3_def, fasth3_def["metadata"])["video_outpaint"])

        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            clip = io.BytesIO()
            Image.new("RGB", (160, 90)).save(clip, format="GIF")
            guide = service.upload_attachment("clip.gif", clip.getvalue())

            self.session.get_model_def.return_value = ltx_def
            self.session.get_default_settings.return_value = {"video_guide_outpainting": "#"}
            s_ltx, _, _ = service._prepare_settings(self.session, {
                "model_type": "ltx", "task_name": "Outpaint a video",
                "video_outpaint_mode": "ratio", "video_outpaint_ratio": "16:9", "video_outpaint_margins": "0 0 0 100",
                "attachments": {"video_guide": guide["path"]},
            })
            self.assertEqual(s_ltx["video_prompt_type"], "VG")
            self.assertEqual(s_ltx["video_guide_outpainting_ratio"], "16:9")
            self.assertEqual(s_ltx["video_guide_outpainting"], "0 0 0 100")

            self.session.get_model_def.return_value = h3_def
            self.session.get_default_settings.return_value = {"custom_settings": {"h3_mask_mode": "shared_timestep"}}
            s_h3, _, _ = service._prepare_settings(self.session, {
                "model_type": "h3", "task_name": "Outpaint a video",
                "video_outpaint_mode": "margins", "video_outpaint_margins": "25 25 25 25",
                "attachments": {"video_guide": guide["path"]},
            })
            self.assertEqual(s_h3["video_prompt_type"], "GV")
            self.assertEqual(s_h3["custom_settings"]["h3_mask_mode"], "grouped_rows")
            self.assertEqual(s_h3["video_guide_outpainting"], "25 25 25 25")
            self.assertEqual(s_h3["video_guide_outpainting_ratio"], "")

            with self.assertRaisesRegex(ValueError, "non-zero outpaint margin"):
                service._prepare_settings(self.session, {
                    "model_type": "h3", "task_name": "Outpaint a video",
                    "video_outpaint_mode": "margins", "video_outpaint_margins": "0 0 0 0",
                    "attachments": {"video_guide": guide["path"]},
                })

            self.session.get_model_def.return_value = fasth3_def
            with self.assertRaisesRegex(ValueError, "Video outpainting requires a supported model"):
                service._prepare_settings(self.session, {
                    "model_type": "fasth3", "task_name": "Outpaint a video",
                    "video_outpaint_mode": "ratio", "video_outpaint_ratio": "16:9",
                    "attachments": {"video_guide": guide["path"]},
                })

            out = Path(directory) / "outpainted.mp4"
            out.touch()
            raw = {
                "type": "WanGP", "model_type": "h3", "video_guide": guide["abs_path"],
                "video_prompt_type": "VU", "video_guide_outpainting": "25 25 25 25", "video_guide_outpainting_ratio": "",
            }
            self.session.get_model_def.return_value = h3_def
            with patch("plugins.studio.service.read_media_settings", return_value=raw):
                saved = service.media_settings(out.name, str(out.stat().st_mtime_ns))
            self.assertEqual(saved["task"], "Outpaint a video")
            self.assertEqual(saved["video_outpaint_mode"], "margins")
            self.assertEqual(saved["video_outpaint_margins"], "25 25 25 25")

    def test_video_edit_modes_strength_and_restore(self):
        v2v_def = {
            "metadata": {"main_output": ["video"], "media_inputs": {"video": {"control": True}}},
            "guide_custom_choices": {"choices": [["In-Context Guide", "VU"], ["V2V Edit", "GV"]]},
        }
        remake_def = {
            "model_type": "viggle_remake_test",
            "metadata": {"main_output": ["video"], "media_inputs": {"video": {"control": True}, "image": {"reference": True}}},
        }
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            guide = service.upload_attachment("clip.mp4", b"video")
            ref = service.upload_attachment("ref.png", _png_bytes())

            self.session.get_model_def.return_value = v2v_def
            self.session.get_default_settings.return_value = {"denoising_strength": 1.0}
            s_edit, _, _ = service._prepare_settings(self.session, {
                "model_type": "v2v", "task_name": "Edit a video",
                "video_edit_mode": "GV", "denoising_strength": 0.65,
                "advanced_overrides": {"denoising_strength": 0.85},
                "attachments": {"video_guide": guide["path"]},
            })
            self.assertEqual(s_edit["video_guide"], guide["abs_path"])
            self.assertEqual(s_edit["video_prompt_type"], "GV")
            self.assertEqual(s_edit["denoising_strength"], 0.65)

            with self.assertRaisesRegex(ValueError, "Unsupported video edit mode"):
                service._prepare_settings(self.session, {
                    "model_type": "v2v", "task_name": "Edit a video",
                    "video_edit_mode": "BAD", "attachments": {"video_guide": guide["path"]},
                })

            self.session.get_model_def.return_value = remake_def
            s_remake, _, _ = service._prepare_settings(self.session, {
                "model_type": "viggle_remake_test",
                "attachments": {"video_guide": guide["path"], "image_refs": [ref["path"]]},
            })
            self.assertEqual(s_remake["video_prompt_type"], "IVU")

            out = Path(directory) / "edited.mp4"
            out.touch()
            self.session.get_model_def.return_value = v2v_def
            raw = {
                "type": "WanGP", "model_type": "v2v", "video_guide": guide["abs_path"],
                "video_prompt_type": "GV", "denoising_strength": 0.65,
            }
            with patch("plugins.studio.service.read_media_settings", return_value=raw):
                saved = service.media_settings(out.name, str(out.stat().st_mtime_ns))
            self.assertEqual(saved["task"], "Edit a video")
            self.assertEqual(saved["video_edit_mode"], "GV")
            self.assertEqual(saved["denoising_strength"], 0.65)

    def test_extract_frame_at_timestamp(self):
        with TemporaryDirectory() as directory:
            service = StudioService(outputs_dir_override=directory)
            try:
                ffmpeg = service._ffmpeg_bin()
            except RuntimeError as error:
                self.skipTest(str(error))
            clip = Path(directory) / "frames.mkv"
            # 10 frames red (0.0s..1.0s), then 10 frames green (1.0s..2.0s) at 10 fps.
            subprocess.run([ffmpeg, "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                            "-s", "32x32", "-r", "10", "-i", "-", "-c:v", "ffv1", str(clip)],
                           input=(bytes([255, 0, 0]) * (10 * 32 * 32) + bytes([0, 255, 0]) * (10 * 32 * 32)),
                           capture_output=True, check=True)
            client = TestClient(create_app(service))
            resp = client.post("/api/gallery/frame", json={
                "path": clip.name, "revision": str(clip.stat().st_mtime_ns), "timestamp": 1.3,
            })
            self.assertEqual(resp.status_code, 200, resp.text)
            with Image.open(service.resolve_safe_file(resp.json()["path"])) as image:
                self.assertEqual(image.convert("RGB").getpixel((0, 0)), (0, 255, 0))

            request = {"path": clip.name, "revision": str(clip.stat().st_mtime_ns)}
            self.assertEqual(len(client.post("/api/gallery/frame-times", json=request).json()["times"]), 20)
            self.assertEqual(client.post("/api/gallery/frame", json=dict(request, timestamp=7)).status_code, 400)
            saved = client.post("/api/gallery/save-frame", json=dict(request, timestamp=0.99)).json()
            output = service.resolve_safe_file(saved["path"])
            with Image.open(output) as image:
                self.assertEqual(image.convert("RGB").getpixel((0, 0)), (255, 0, 0))
            self.assertEqual(service._read_sources(output)["timestamp"], 0.9)
            with patch.object(service, "_run_ffmpeg", return_value=Mock(returncode=1)):
                self.assertEqual(client.post("/api/gallery/frame", json=dict(request, timestamp=0.2)).status_code, 400)

    def test_editor_outpaint_preview_composite_restore_and_cancel(self):
        from plugins.studio.service import _capabilities_for
        with TemporaryDirectory() as directory:
            root = Path(directory)
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            md = self.session.get_model_def.return_value
            md.update(image_ref_choices={"choices": [["Main", "KI"], ["Reference", "I"]]})
            meta = md["metadata"]
            meta["media_inputs"] = {"image": {"reference": True}}
            self.assertTrue(_capabilities_for(md, meta)["image_outpaint_editor"])
            self.assertFalse(_capabilities_for(dict(md, matting=True, inpaint_support=True), meta)["image_outpaint"])
            self.assertFalse(_capabilities_for(dict(md, inpaint_support=True), meta)["image_outpaint_editor"])
            self.assertFalse(_capabilities_for(dict(md, video_guide_outpainting=[1]), meta)["image_outpaint_editor"])
            Image.new("RGB", (160, 160), "red").save(root / "scene.png")
            data = dict(model_type="editor", task_name="Outpaint image", prompt="Continue the sky",
                        attachments={"image_guide": "scene.png"}, resolution_tier="320x160",
                        video_outpaint_mode="margins", video_outpaint_margins="0 0 0 100")
            self.assertEqual(service.preview_prompt(data)["prompt"], service._prepare_settings(self.session, data)[0]["prompt"])
            self.assertEqual(service.preview_output(data)["placement"], (0, 0, 160, 160))
            left = dict(data, video_outpaint_mode="ratio", video_outpaint_ratio="2:1",
                        video_outpaint_margins="0 0 100 0")
            self.assertEqual(service.preview_output(left)["placement"], (160, 0, 160, 160))
            with self.assertRaisesRegex(ValueError, "already matches"):
                service.preview_output(dict(left, video_outpaint_ratio="1:1"))
            events = []
            service.subscribe(events.append)
            def submit(settings, callbacks):
                self.assertEqual(settings["video_prompt_type"], "KI")
                self.assertIn("Continue the sky", settings["prompt"])
                with Image.open(settings["image_refs"][0]) as guide:
                    self.assertEqual(guide.size, (320, 160))
                raw = root / (settings["output_filename"] + ".png")
                img = Image.new("RGB", (320, 160), "blue")
                img.save(raw)
                callbacks.on_progress(SimpleNamespace(progress=1))
                callbacks.on_preview(SimpleNamespace(image=img))
                return SimpleNamespace(cancel=Mock(), result=lambda: SimpleNamespace(success=True, generated_files=[str(raw)]))
            self.session.submit_task.side_effect = submit
            for cancel in (True, False):
                with patch("plugins.studio.service.threading.Thread") as thread:
                    job = service.generate(data)["jobs"][0]
                if cancel:
                    service.cancel_job(job["id"])
                service._watch_job(*thread.call_args.kwargs["args"])
                record = service._jobs[job["id"]]
                self.assertEqual(record["status"], "cancelled" if cancel else "done", record["error"])
                self.assertFalse(list(root.glob("studioOutpaint_*")))
                self.assertFalse(list(root.glob(".studio-outpaint-*")))
            self.assertTrue(any(e["type"] == "preview" for e in events))
            result = Path(record["outputs"][0])
            with Image.open(result) as img:
                self.assertEqual(img.getpixel((0, 0)), (255, 0, 0))
                self.assertEqual(img.getpixel((250, 80)), (0, 0, 255))
                self.assertTrue(0 < img.getpixel((159, 80))[0] < 255)
            saved = service.image_settings(result.name, str(result.stat().st_mtime_ns))
            self.assertEqual(service._extract_lineage(result)["alignment"],
                             dict(kind="outpaint", box=[0, 0, 160, 160]))
            self.assertEqual(saved["task"], "Outpaint image")
            self.assertEqual(saved["prompt"], data["prompt"])
            self.assertEqual(saved["attachments"]["image_guide"]["path"], "scene.png")
            self.assertNotIn("image_refs", saved["attachments"])
            self.assertEqual(saved["video_outpaint_margins"], "0 0 0 100")

    def test_comparison_outpaint_saved_size(self):
        from plugins.studio.service import _outpaint_box
        geometry = dict(source="160x160", margins="0 0 100 0", ratio="", native=False,
                        resolution="320x160", quantum=16)
        self.assertEqual(_outpaint_box(geometry, (640, 320)), [320, 0, 320, 320])
        self.assertEqual(_outpaint_box(dict(geometry, native=True), (640, 320)), [320, 0, 320, 320])

    def test_image_outpaint_native_and_inpaint_padded_fallback(self):
        from io import BytesIO
        from plugins.studio.service import _capabilities_for
        native_def = {
            "metadata": {"main_output": ["image"]},
            "image_outputs": True,
            "inpaint_support": True,
            "video_guide_outpainting": [1, 2],
            "guide_preprocessing": {"selection": ["", "PV", "MV"]},
        }
        inpaint_only_def = {
            "metadata": {"main_output": ["image"]},
            "image_outputs": True,
            "inpaint_support": True,
            "inpaint_video_prompt_type": "VA",
        }
        self.assertTrue(_capabilities_for(native_def, native_def["metadata"])["image_outpaint_native"])
        self.assertTrue(_capabilities_for(inpaint_only_def, inpaint_only_def["metadata"])["image_outpaint"])
        self.assertFalse(_capabilities_for(inpaint_only_def, inpaint_only_def["metadata"])["image_outpaint_native"])

        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            buf = BytesIO()
            Image.new("RGB", (128, 128), (20, 120, 220)).save(buf, format="PNG")
            src = service.upload_attachment("square.png", buf.getvalue())

            self.session.get_model_def.return_value = native_def
            self.session.get_default_settings.return_value = {"image_mode": 1, "video_guide_outpainting": "#"}
            s_nat, _, _ = service._prepare_settings(self.session, {
                "model_type": "flux2_dev", "task_name": "Outpaint image",
                "video_outpaint_mode": "ratio", "video_outpaint_ratio": "16:9", "video_outpaint_margins": "0 0 50 50",
                "attachments": {"image_guide": src["path"]},
            })
            self.assertEqual(s_nat["image_mode"], 1)
            self.assertEqual(s_nat["image_guide"], src["abs_path"])
            self.assertEqual(s_nat["video_guide_outpainting_ratio"], "16:9")

            self.session.get_model_def.return_value = inpaint_only_def
            self.session.get_default_settings.return_value = {"image_mode": 1}
            s_pad, _, _ = service._prepare_settings(self.session, {
                "model_type": "fibo2_dev", "task_name": "Outpaint image",
                "video_outpaint_mode": "margins", "video_outpaint_margins": "25 25 25 25",
                "attachments": {"image_guide": src["path"]},
            })
            self.assertEqual(s_pad["image_mode"], 2)
            self.assertEqual(s_pad["video_prompt_type"], "VA")
            self.assertEqual(s_pad["resolution"], "720x720")
            with Image.open(s_pad["image_mask"]) as mask_img:
                self.assertEqual(mask_img.size, (720, 720))
                self.assertEqual(mask_img.getpixel((0, 0)), 255)
                self.assertEqual(mask_img.getpixel((360, 360)), 0)

            out = Path(directory) / "outpainted.png"
            out.touch()
            service._save_sources(out, {
                "image_guide": src["path"],
                "outpaint": {"mode": "margins", "ratio": "", "margins": "25 25 25 25"},
            })
            raw = {"type": "WanGP", "model_type": "fibo2_dev", "image_mode": 2, "video_prompt_type": "VA"}
            with patch("plugins.studio.service.read_media_settings", return_value=raw):
                saved = service.media_settings(out.name, str(out.stat().st_mtime_ns))
            self.assertEqual(saved["task"], "Outpaint image")
            self.assertEqual(saved["video_outpaint_mode"], "margins")
            self.assertEqual(saved["video_outpaint_margins"], "25 25 25 25")
            self.assertEqual(saved["attachments"]["image_guide"]["path"], src["path"])

    def test_image_to_image_control_and_restore(self):
        img_def = {
            "metadata": {"main_output": ["image"]},
            "image_outputs": True,
            "inpaint_support": True,
            "guide_custom_choices_image": {"choices": [["Control Image", "V"], ["Masked Control", "VG"]]},
        }
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            guide = service.upload_attachment("src.png", _png_bytes())
            self.session.get_model_def.return_value = img_def
            self.session.get_default_settings.return_value = {"image_mode": 1, "denoising_strength": 1.0}
            s_img, _, _ = service._prepare_settings(self.session, {
                "model_type": "krea", "task_name": "Image to image",
                "image_edit_mode": "VG", "denoising_strength": 0.55,
                "advanced_overrides": {"denoising_strength": 0.85},
                "attachments": {"image_guide": guide["path"]},
            })
            self.assertEqual(s_img["image_mode"], 1)
            self.assertEqual(s_img["image_guide"], guide["abs_path"])
            self.assertEqual(s_img["video_prompt_type"], "VG")
            self.assertEqual(s_img["denoising_strength"], 0.55)

            with self.assertRaisesRegex(ValueError, "Unsupported image edit mode"):
                service._prepare_settings(self.session, {
                    "model_type": "krea", "task_name": "Image to image",
                    "image_edit_mode": "BAD", "attachments": {"image_guide": guide["path"]},
                })

            out = Path(directory) / "styled.png"
            out.touch()
            raw = {
                "type": "WanGP", "model_type": "krea", "image_mode": 1,
                "image_guide": guide["abs_path"], "video_prompt_type": "VG", "denoising_strength": 0.55,
            }
            with patch("plugins.studio.service.read_media_settings", return_value=raw):
                saved = service.media_settings(out.name, str(out.stat().st_mtime_ns))
            self.assertEqual(saved["task"], "Image to image")
            self.assertEqual(saved["image_edit_mode"], "VG")
            self.assertEqual(saved["denoising_strength"], 0.55)

    def test_hidden_guide_selector_defaulting_off_is_not_image_edit(self):
        # Fibo 2.0 Edit Turbo / Krea 2 Edit declare a hidden Control Image
        # selector that defaults to off: plain image-to-image is rejected by
        # the model ("requires Reference Images or a Control Image with a
        # mask"), so Studio must not offer them as img2img models. They edit
        # by reference (or masked inpaint) instead.
        from plugins.studio.service import _capabilities_for, _image_edit_choices

        fibo_def = {
            "metadata": {"main_output": ["image"],
                         "media_inputs": {"image": {"reference": True}}},
            "image_outputs": True,
            "inpaint_support": True,
            "inpaint_video_prompt_type": "VA",
            "guide_custom_choices_image": {
                "choices": [["No Control Image", ""], ["Control Image", "V"]],
                "letters_filter": "V", "default": "", "visible": False,
            },
            "image_ref_choices": {
                "choices": [["First Reference Defines Output Dimensions", "KI"],
                            ["Use References with Selected Output Dimensions", "I"]],
                "letters_filter": "KI", "default": "KI",
            },
        }
        caps = _capabilities_for(fibo_def, fibo_def["metadata"])
        self.assertFalse(caps["image_edit"])
        self.assertTrue(caps["ref_images"])
        self.assertTrue(caps["inpaint"])
        self.assertEqual(_image_edit_choices(fibo_def), [])

        # A hidden selector that forces the guide on is a real control model.
        forced_def = {
            "metadata": {"main_output": ["image"]},
            "image_outputs": True,
            "guide_preprocessing": {"selection": ["V"], "labels": {"V": "Control Image"},
                                    "visible": False},
        }
        self.assertTrue(_capabilities_for(forced_def, forced_def["metadata"])["image_edit"])

        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            guide = service.upload_attachment("src.png", _png_bytes())
            self.session.get_model_def.return_value = fibo_def
            self.session.get_default_settings.return_value = {
                "image_mode": 1, "video_prompt_type": "KI", "denoising_strength": 1.0,
            }
            # AI Upscale re-render route for reference editors: picture as a
            # reference, edited at the selected (exact) size via mode "I".
            settings, _, _ = service._prepare_settings(self.session, {
                "model_type": "fibo2_edit_turbo", "task_name": "Edit with references",
                "reference_mode": "I", "aspect": "9:16", "resolution_tier": "1088x1920",
                "attachments": {"image_refs": [guide["path"]]},
            })
            self.assertEqual(settings["video_prompt_type"], "I")
            self.assertEqual(settings["image_refs"], [guide["abs_path"]])
            self.assertNotIn("image_guide", settings)
            self.assertEqual(settings["resolution"], "1088x1920")

            with self.assertRaisesRegex(ValueError, "does not support image-to-image"):
                service._prepare_settings(self.session, {
                    "model_type": "fibo2_edit_turbo", "task_name": "Image to image",
                    "attachments": {"image_guide": guide["path"]},
                })

    def test_crop_image_endpoint(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            src = Path(directory) / "quadrants.png"
            canvas = Image.new("RGB", (64, 64), (255, 0, 0))
            canvas.paste(Image.new("RGB", (32, 32), (0, 200, 50)), (32, 32))
            canvas.save(src, format="PNG")
            client = TestClient(create_app(service))
            resp = client.post("/api/gallery/crop", json={
                "path": src.name, "revision": str(src.stat().st_mtime_ns),
                "x": 32, "y": 32, "width": 32, "height": 32,
            })
            self.assertEqual(resp.status_code, 200, resp.text)
            data = resp.json()
            self.assertEqual(data["kind"], "image")
            with Image.open(service.resolve_safe_file(data["path"])) as cropped:
                self.assertEqual(cropped.size, (32, 32))
                self.assertEqual(cropped.getpixel((10, 10)), (0, 200, 50))

            spec = dict(path=src.name, revision=str(src.stat().st_mtime_ns),
                        x=16, y=16, width=48, height=32, rotate=90, flip=True)
            rotated = client.post("/api/gallery/crop", json=spec)
            self.assertEqual(rotated.status_code, 200, rotated.text)
            saved = rotated.json()
            self.assertTrue(saved["lineage"]["has_crop"])
            self.assertEqual(saved["lineage"]["alignment"],
                             dict(kind="crop", box=[16, 16, 48, 32], rotate=90, flip=True))
            restored = service.image_settings(saved["path"], saved["revision"])
            self.assertEqual(restored["recipe"], {**spec, "output_width": 32, "output_height": 48})
            with Image.open(service.resolve_safe_file(rotated.json()["path"])) as image:
                self.assertEqual(image.size, (32, 48))
                self.assertEqual(image.getpixel((2, 2)), (0, 200, 50))
                self.assertEqual(image.getpixel((2, 45)), (255, 0, 0))
            self.assertEqual(client.post("/api/gallery/crop", json={**spec, "rotate": 45}).status_code, 422)
            with Image.open(src) as original:
                self.assertEqual(original.size, (64, 64))

    def test_inpaint_rgba_mask_normalized_to_grayscale(self):
        from io import BytesIO
        self.session.get_model_def.return_value = {
            "metadata": {"main_output": ["image"]}, "image_outputs": True, "inpaint_support": True,
        }
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            gbuf = BytesIO()
            Image.new("RGB", (32, 32), (10, 20, 30)).save(gbuf, format="PNG")
            guide = service.upload_attachment("base.png", gbuf.getvalue())

            for name, bg_rgba in (("opaque.png", (0, 0, 0, 255)), ("alpha.png", (255, 255, 255, 0))):
                with self.subTest(name=name):
                    mbuf = BytesIO()
                    rgba = Image.new("RGBA", (32, 32), bg_rgba)
                    rgba.paste(Image.new("RGBA", (12, 12), (255, 255, 255, 255)), (10, 10))
                    rgba.save(mbuf, format="PNG")
                    mask = service.upload_attachment(name, mbuf.getvalue())
                    settings, _, _ = service._prepare_settings(self.session, {
                        "model_type": "example", "task_name": "Inpaint",
                        "attachments": {"image_guide": guide["path"], "image_mask": mask["path"]},
                    })
                    with Image.open(settings["image_mask"]) as normalized:
                        self.assertEqual(normalized.mode, "L")
                        self.assertEqual(normalized.getpixel((0, 0)), 0)
                        self.assertEqual(normalized.getpixel((15, 15)), 255)

    def test_image_outpaint_resolution_tier_and_budget_cap(self):
        from io import BytesIO
        fibo_def = {
            "metadata": {"main_output": ["image"]},
            "image_outputs": True,
            "inpaint_support": True,
            "inpaint_video_prompt_type": "VA",
            "resolution_budget": "1152x1024",
            "vae_block_size": 16,
        }
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            buf = BytesIO()
            Image.new("RGB", (720, 1280), (40, 80, 120)).save(buf, format="PNG")
            src = service.upload_attachment("portrait.png", buf.getvalue())
            self.session.get_model_def.return_value = fibo_def
            self.session.get_default_settings.return_value = {"image_mode": 1}

            for tier, expected_res in (("480p", "720x720"), ("720p", "1024x1024"), ("1080p", "1072x1072")):
                with self.subTest(tier=tier):
                    s, _, _ = service._prepare_settings(self.session, {
                        "model_type": "fibo2_edit_turbo", "task_name": "Outpaint image",
                        "resolution_tier": tier,
                        "video_outpaint_mode": "ratio", "video_outpaint_ratio": "1:1", "video_outpaint_margins": "0 0 50 50",
                        "attachments": {"image_guide": src["path"]},
                    })
                    self.assertEqual(s["resolution"], expected_res)
                    w, h = map(int, s["resolution"].split("x"))
                    self.assertLessEqual(w * h, 1152 * 1024)
                    self.assertEqual((w % 16, h % 16), (0, 0))
                    with Image.open(s["image_mask"]) as mask_img, Image.open(s["image_guide"]) as guide_img:
                        self.assertEqual(mask_img.size, (w, h))
                        self.assertEqual(guide_img.size, (w, h))
                        self.assertEqual(mask_img.getpixel((w // 2, h // 2)), 0)
                        self.assertEqual(mask_img.getpixel((0, h // 2)), 255)
                        self.assertEqual(mask_img.getpixel((w - 1, h // 2)), 255)

            s_margin, _, _ = service._prepare_settings(self.session, {
                "model_type": "fibo2_edit_turbo", "task_name": "Outpaint image",
                "resolution_tier": "480p",
                "video_outpaint_mode": "margins", "video_outpaint_margins": "25 25 25 25",
                "attachments": {"image_guide": src["path"]},
            })
            mw, mh = map(int, s_margin["resolution"].split("x"))
            self.assertEqual(mw, 480)
            self.assertLessEqual(mw * mh, 1152 * 1024)
            self.assertEqual((mw % 16, mh % 16), (0, 0))

    @patch("plugins.studio.service.threading.Thread")
    def test_cancel_before_handle_progress_monotonic_and_partial_batch(self, thread):
        handle = Mock()
        def submit_then_cancel(settings, callbacks=None):
            job_id = next(reversed(self.service._jobs))
            self.service.cancel_job(job_id)
            return handle
        self.session.submit_task.side_effect = submit_then_cancel
        result = self.service.generate({"model_type": "example", "seed": 1})
        job_id = result["jobs"][0]["id"]
        handle.cancel.assert_called_once_with()
        self.assertEqual(self.service._jobs[job_id]["status"], "cancelling")
        callbacks = self.session.submit_task.call_args.kwargs["callbacks"]
        callbacks.on_progress(SimpleNamespace(phase="running", status="Working", progress=50))
        self.assertEqual(self.service._jobs[job_id]["status"], "cancelling")
        self.service._jobs[job_id]["status"] = "done"
        callbacks.on_progress(SimpleNamespace(phase="running", status="Working", progress=60))
        self.assertEqual(self.service._jobs[job_id]["status"], "done")
        # Cancelling a finished job must not poke its handle again.
        self.service.cancel_job(job_id)
        handle.cancel.assert_called_once_with()

        self.session.submit_task.side_effect = [Mock(), RuntimeError("queue full")]
        partial = self.service.generate({"model_type": "example", "seed": 2, "batch_size": 2})
        self.assertTrue(partial["partial"])
        self.assertEqual(len(partial["jobs"]), 1)
        self.assertIn("1 of 2 queued", partial["error"])

    def test_upload_and_override_bounds(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            with self.assertRaisesRegex(ValueError, "not a readable image"):
                service.upload_attachment("fake.png", b"not an image")
            import io
            buffer = io.BytesIO()
            Image.new("RGB", (8, 8)).save(buffer, format="PNG")
            uploaded = service.upload_attachment("real.png", buffer.getvalue())
            self.assertEqual(uploaded["kind"], "image")
            trash = Path(directory) / ".studio-trash" / "abc"
            trash.mkdir(parents=True)
            (trash / "gone.png").write_bytes(buffer.getvalue())
            with self.assertRaises(PermissionError):
                service.resolve_safe_file(".studio-trash/abc/gone.png")
        with self.assertRaisesRegex(ValueError, "guidance_scale must be at most"):
            self.service._prepare_settings(self.session, {
                "model_type": "example", "advanced_overrides": {"guidance_scale": 999},
            })
        with self.assertRaisesRegex(ValueError, "must be text"):
            self.service._prepare_settings(self.session, {
                "model_type": "example", "advanced_overrides": {"style": 3},
            })

    def test_csrf_origin_guard_and_no_docs(self):
        from plugins.studio.api import _same_origin

        self.assertFalse(_same_origin({"origin": "null"}))
        self.assertFalse(_same_origin({"origin": "null", "host": ""}))
        client = TestClient(create_app(self.service))
        # Cross-site POST (foreign or null Origin) is refused before reaching the route.
        res = client.post("/api/jobs/nope/cancel", headers={"Origin": "https://evil.example"})
        self.assertEqual(res.status_code, 403)
        res = client.post("/api/jobs/nope/cancel", headers={"Origin": "null"})
        self.assertEqual(res.status_code, 403)
        # Same-origin and Origin-less requests pass the guard (route may 404).
        res = client.post("/api/jobs/nope/cancel", headers={"Origin": "http://testserver"})
        self.assertNotEqual(res.status_code, 403)
        res = client.post("/api/jobs/nope/cancel")
        self.assertNotEqual(res.status_code, 403)
        # Cross-origin WebSocket connections are refused.
        with self.assertRaises(Exception):
            with client.websocket_connect("/api/events", headers={"Origin": "https://evil.example"}):
                pass
        # FastAPI docs/openapi are not exposed.
        self.assertEqual(client.get("/docs").status_code, 404)
        self.assertEqual(client.get("/openapi.json").status_code, 404)

    def test_plugin_version_matches_plugin_info(self):
        from plugins.studio.plugin import StudioPlugin
        info = json.loads((Path(__file__).parents[1] / "plugin_info.json").read_text(encoding="utf-8"))
        self.assertEqual(StudioPlugin().version, info["version"])

    def test_override_choices_validate_values_not_labels(self):
        # WanGP custom-setting choices are (label, value) pairs; the UI
        # sends the value, so validation must accept values, not labels.
        self.session.get_model_def.return_value = {
            "metadata": {"main_output": ["image"]}, "lock_inference_steps": True, "no_lora": True,
            "custom_settings": [{
                "id": "mask_mode", "type": "string",
                "choices": [("Grouped Rows", "grouped_rows"), ("Enabled (Transparent PNG Cutout)", "Enabled")],
            }],
        }
        self.session.get_default_settings.return_value = {
            "num_inference_steps": 8, "guidance_scale": 1,
            "custom_settings": {"mask_mode": "grouped_rows"},
        }
        settings, _, _ = self.service._prepare_settings(self.session, {
            "model_type": "example", "advanced_overrides": {"mask_mode": "Enabled"},
        })
        self.assertEqual(settings["custom_settings"]["mask_mode"], "Enabled")
        with self.assertRaisesRegex(ValueError, "mask_mode must be one of"):
            self.service._prepare_settings(self.session, {
                "model_type": "example", "advanced_overrides": {"mask_mode": "Enabled (Transparent PNG Cutout)"},
            })

    @patch("plugins.studio.service.threading.Thread")
    def test_video_and_svg_live_previews(self, thread):
        # Video jobs preview too: TinyVAE sends an MP4 clip plus a poster
        # frame; post-processors may send SVG markup instead of an image.
        self.session.get_model_def.return_value = {
            "metadata": {"main_output": ["video"]}, "lock_inference_steps": True, "no_lora": True,
        }
        result = self.service.generate({"model_type": "example", "seed": 7})
        job = result["jobs"][0]["id"]
        preview = self.session.submit_task.call_args.kwargs["callbacks"].on_preview
        preview(SimpleNamespace(image=Image.new("RGB", (16, 9)), video=b"fake-mp4"))
        stored = self.service._previews[job]
        self.assertTrue(stored["image"].startswith("data:image/jpeg;base64,"))
        self.assertTrue(stored["video"].startswith("data:video/mp4;base64,"))
        svg = SimpleNamespace(data_uri=lambda: "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=")
        preview(SimpleNamespace(image=svg, video=None))
        self.assertEqual(self.service._previews[job]["image"], "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=")
        self.assertIsNone(self.service._previews[job]["video"])

    def test_delete_image_moves_sidecars_and_rolls_back(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            img = Path(directory) / "sample.png"
            img.write_bytes(_png_bytes())
            sidecar = img.with_suffix(".json")
            sidecar.write_text(json.dumps({"type": "WanGP", "model_type": "example"}), encoding="utf-8")
            service._save_sources(img, {"image_refs": ["ref.png"]})
            links = service._source_links(img)
            self.assertTrue(links.is_file())
            rev = str(img.stat().st_mtime_ns)

            with self.assertRaisesRegex(ValueError, "file changed"):
                service.delete_image(img.name, "0")

            real_rename = Path.rename
            calls = []

            def fail_second_rename(self_path, target):
                calls.append(self_path)
                if len(calls) == 2:
                    raise OSError("disk full")
                return real_rename(self_path, target)

            with patch.object(Path, "rename", fail_second_rename):
                with self.assertRaises(OSError):
                    service.delete_image(img.name, rev)
            # Rolled back cleanly on partial move failure.
            self.assertTrue(img.is_file())
            self.assertTrue(sidecar.is_file())
            self.assertTrue(links.is_file())

            res = service.delete_image(img.name, rev)
            self.assertEqual(res["deleted"], "sample.png")
            self.assertRegex(res["trash_id"], r"^[0-9a-f]{32}$")
            self.assertFalse(img.exists())
            self.assertFalse(sidecar.exists())
            self.assertFalse(links.exists())
            trashed = list((Path(directory) / ".studio-trash").glob("*/*"))
            self.assertEqual({p.name for p in trashed}, {"sample.png", "sample.json", links.name})

            restored = service.restore_trash(res["trash_id"])
            self.assertEqual(restored, {"restored": "sample.png"})
            self.assertTrue(img.is_file())
            self.assertTrue(sidecar.is_file())
            self.assertTrue(links.is_file())
            self.assertFalse((Path(directory) / ".studio-trash" / res["trash_id"]).exists())
            with self.assertRaises(ValueError):
                service.restore_trash("../bad")
            with self.assertRaises(FileNotFoundError):
                service.restore_trash("0" * 32)

    def test_list_gallery_caches_metadata_by_stat(self):
        from plugins.studio import service as studio_service

        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            img = Path(directory) / "out.png"
            img.write_bytes(_png_bytes())
            img.with_suffix(".json").write_text(
                json.dumps({"type": "WanGP", "model_type": "example", "prompt": "a castle"}), encoding="utf-8"
            )
            (Path(directory) / ".studio-trash" / "t1").mkdir(parents=True)
            (Path(directory) / ".studio-trash" / "t1" / "trashed.png").write_bytes(_png_bytes())
            (Path(directory) / "studio_uploads").mkdir(parents=True)
            (Path(directory) / "studio_uploads" / "up.png").write_bytes(_png_bytes())

            real_read = studio_service.read_media_settings
            with patch.object(studio_service, "read_media_settings", side_effect=real_read) as reader:
                first = service.list_gallery()
                self.assertEqual([item["name"] for item in first], ["out.png"])
                self.assertEqual(first[0]["settings"]["prompt"], "a castle")
                self.assertEqual(reader.call_count, 1)

                second = service.list_gallery()
                self.assertEqual(second[0]["settings"]["prompt"], "a castle")
                self.assertEqual(reader.call_count, 1)

                # A sidecar may change while the media file stays untouched.
                img.with_suffix(".json").unlink()
                self.assertEqual(service.list_gallery()[0]["settings"], {})
                img.with_suffix(".json").write_text(
                    json.dumps({"type": "WanGP", "prompt": "the replacement"}), encoding="utf-8")
                self.assertEqual(service.list_gallery()[0]["settings"]["prompt"], "the replacement")
                self.assertEqual(reader.call_count, 3)

                # Mutate size + prompt -> cache key misses and reloads metadata.
                img.write_bytes(_png_bytes((16, 16)))
                img.with_suffix(".json").write_text(
                    json.dumps({"type": "WanGP", "model_type": "example", "prompt": "a forest"}), encoding="utf-8"
                )
                third = service.list_gallery()
                self.assertEqual(third[0]["settings"]["prompt"], "a forest")
                self.assertEqual(reader.call_count, 4)

    def test_enhance_input_order_and_visual_fallback(self):
        host = Mock(server_config={"enhancer_enabled": 1})
        host.get_model_def.return_value = {}
        host.enhance_prompt.return_value = ("enhanced", None, None)
        session = Mock()
        session._state = {}
        session.merge_settings_with_defaults.side_effect = dict
        service = StudioService(plugin=host, session_override=session)
        settings = dict(model_type="example", image_start="start.png", image_end="end.png",
                        image_refs=["a.png","b.png"], image_mode=0, video_prompt_type="I",
                        image_prompt_type="SE", audio_prompt_type="", multi_images_gen_type=0,
                        multi_prompts_gen_type=0)
        for choices, expected in [([("Text","T"),("Visual","TI")],"TI"), ([("Text","T")],"T")]:
            host.get_prompt_enhancer_choices.return_value = (choices, expected, None)
            with patch.object(service, "_prepare_settings", return_value=(settings, {}, "video")):
                service.enhance({"prompt":"Use image 1"})
            args = host.enhance_prompt.call_args.args
            self.assertEqual(args[3], expected)
            inputs = args[0]["all_settings"]["example"]
            self.assertEqual(inputs["image_start"], [("start.png",None)])
            self.assertEqual(inputs["image_end"], [("end.png",None)])
            self.assertEqual(inputs["image_refs"], [("a.png",None),("b.png",None)])

    def test_song_draft(self):
        host = Mock(server_config={"enhancer_enabled": 1})
        host.get_model_def.return_value = {"alt_prompt": {"label": "Music Caption"}}
        host.get_prompt_enhancer_choices.return_value = ([("Text", "T")], "T", None)
        session = Mock(_state={})
        session.merge_settings_with_defaults.side_effect = dict
        service = StudioService(plugin=host, session_override=session)
        settings = dict(model_type="song", image_mode=0, video_prompt_type="", alt_prompt="oud")
        payload = dict(song_draft=True, task_name="Music", prompt="Home in Cairo")
        lyrics = "[Verse]\nHome again\n[Chorus]\nCairo"
        with patch.object(service, "_prepare_settings", return_value=(settings, {}, "audio")):
            host.exec_prompt_enhancer_engine.return_value = [["Style: oud pop\n" + lyrics]]
            self.assertEqual(service.enhance(payload), dict(prompt=lyrics, alt_prompt="oud pop"))
            self.assertIn("oud", host.exec_prompt_enhancer_engine.call_args.args[4][0])
            self.assertNotIn("text_prompt_enhancer_instructions", host.get_model_def.return_value)
            host.exec_prompt_enhancer_engine.return_value = [["Style: oud pop\n[Verse]"]]
            with self.assertRaisesRegex(ValueError, "incomplete"):
                service.enhance(payload)

    def test_enhance_rejects_concurrent_before_prepare(self):
        self.assertTrue(self.service._enhance_lock.acquire(blocking=False))
        try:
            with patch.object(self.service, "_prepare_settings") as prepare:
                with self.assertRaisesRegex(ValueError, "already enhancing"):
                    self.service.enhance({"model_type": "example", "prompt": "a cat"})
                prepare.assert_not_called()
        finally:
            self.service._enhance_lock.release()

    def test_api_routes_gallery_upload_and_file_safety(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            client = TestClient(create_app(service))

            index_res = client.get("/")
            self.assertEqual(index_res.status_code, 200)
            self.assertIn("text/html", index_res.headers["content-type"])

            self.assertEqual(client.get("/assets/js/app.js").status_code, 200)
            self.assertEqual(client.get("/assets/../api.py").status_code, 404)

            good_up = client.post("/api/upload", files={"file": ("ref.png", _png_bytes(), "image/png")})
            self.assertEqual(good_up.status_code, 200)
            self.assertEqual(good_up.json()["kind"], "image")

            bad_up = client.post("/api/upload", files={"file": ("bad.png", b"not-a-png", "image/png")})
            self.assertEqual(bad_up.status_code, 400)

            out = Path(directory) / "gen.png"
            out.write_bytes(_png_bytes())
            gallery = client.get("/api/gallery")
            self.assertEqual(gallery.status_code, 200)
            items = gallery.json()["items"]
            self.assertEqual([i["name"] for i in items], ["gen.png"])

            self.assertEqual(client.get("/api/file", params={"path": "gen.png"}).status_code, 200)

            del_res = client.post("/api/gallery/delete", json={"path": "gen.png", "revision": items[0]["revision"]})
            self.assertEqual(del_res.status_code, 200)
            trash_id = del_res.json()["trash_id"]
            self.assertEqual(client.get("/api/gallery").json()["items"], [])

            trashed = next((Path(directory) / ".studio-trash").glob("*/*")).relative_to(directory).as_posix()
            self.assertEqual(client.get("/api/file", params={"path": trashed}).status_code, 403)

            self.assertEqual(client.post("/api/gallery/restore-trash", json={"trash_id": "bad"}).status_code, 400)
            self.assertEqual(client.post("/api/gallery/restore-trash", json={"trash_id": "0" * 32}).status_code, 404)
            undo_res = client.post("/api/gallery/restore-trash", json={"trash_id": trash_id})
            self.assertEqual(undo_res.status_code, 200)
            self.assertEqual(undo_res.json(), {"restored": "gen.png"})
            self.assertEqual([i["name"] for i in client.get("/api/gallery").json()["items"]], ["gen.png"])

    @patch("plugins.studio.service.threading.Thread")
    def test_model_threshold_precision_and_integer_fallback(self, thread):
        md = self.session.get_model_def.return_value
        spec = dict(type="number", min=0.7, max=1.0, step=0.0001, label="Phase 2 Noise Level Start")
        md.update(guidance_max_phases=2, switch_threshold=spec)
        defaults = self.session.get_default_settings.return_value
        defaults.update(switch_threshold=0.7)
        field = next(f for f in self.service._model_fields(md, defaults) if f["key"] == "switch_threshold")
        self.assertEqual({k: field[k] for k in spec}, spec)
        for value in (0.7, 0.9035, 0.909375, 0.834942, 1.0):
            self.service.generate(dict(model_type="example", advanced_overrides={"switch_threshold": value}))
            self.assertEqual(self.session.submit_task.call_args.args[0]["switch_threshold"], value)
        for value in (0, 0.69, 1.01):
            with self.assertRaises(ValueError):
                self.service.generate(dict(model_type="example", advanced_overrides={"switch_threshold": value}))
        del md["switch_threshold"]
        with self.assertRaisesRegex(ValueError, "whole number"):
            self.service.generate(dict(model_type="example", advanced_overrides={"switch_threshold": 0.7}))

    def test_video_mask_round_trip(self):
        model = {"metadata": {"main_output": ["video"], "media_inputs": {"video": {"control": True, "mask": True}}},
                 "guide_custom_choices": {"choices": [["Video control", "GV"]]}}
        self.session.get_model_def.return_value = model
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            guide = service.upload_attachment("clip.mp4", b"video")
            output = Path(directory) / "result.mp4"
            output.touch()
            revision = str(output.stat().st_mtime_ns)
            for name, data in [("mask.png", _png_bytes()), ("mask.mp4", b"mask")]:
                mask = service.upload_attachment(name, data)
                raw = dict(type="WanGP", model_type="example", video_prompt_type="GVA")
                service._save_sources(output, dict(video_guide=guide["path"], video_mask=mask["path"]))
                with patch("plugins.studio.service.read_media_settings", return_value=raw):
                    restored = service.media_settings(output.name, revision)
                    self.assertEqual(restored["video_edit_mode"], "GV")
                    attachments = {k: v["path"] for k, v in restored["attachments"].items()}
                    payload = dict(model_type="example", task_name="Edit a video", attachments=attachments,
                                   video_edit_mode=restored["video_edit_mode"])
                    settings = service._prepare_settings(self.session, payload)[0]
                    self.assertEqual(settings["video_mask"], mask["abs_path"])
                    self.assertEqual(settings["video_prompt_type"], "GVA")
                    Path(mask["abs_path"]).unlink()
                    missing = service.media_settings(output.name, revision)
                    self.assertTrue(missing["attachments"]["video_mask"]["missing"])
            model["metadata"]["media_inputs"]["video"]["mask"] = False
            with self.assertRaisesRegex(ValueError, "Unsupported inputs: video_mask"):
                service._prepare_settings(self.session, payload)

    def test_output_size_matches_video_submission(self):
        model = {"metadata": {"main_output": ["video"], "media_inputs": {"video": {"control": True}}},
                 "video_guide_outpainting": [0], "guide_custom_choices": {"choices": [["Control", "VG"]]}}
        self.session.get_model_def.return_value = model
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            client = TestClient(create_app(service))
            guide = service.upload_attachment("clip.mp4", b"video")
            payload = dict(model_type="example", task_name="Outpaint a video", video_outpaint_mode="ratio",
                           attachments={"video_guide": guide["path"]}, resolution_tier="720p")
            for ratio, expected in [("16:9", "1280x720"), ("9:16", "720x1280"), ("1:1", "1024x1024")]:
                for aspect in ["16:9", "9:16"]:
                    payload.update(aspect=aspect, video_outpaint_ratio=ratio)
                    readout = client.post("/api/output-size", json=payload).json()
                    settings = service._prepare_settings(self.session, payload)[0]
                    self.assertEqual(readout["resolution"], expected)
                    self.assertEqual(settings["resolution"], expected)
                    self.assertEqual(readout["video_length"], settings["video_length"])
            model.update(max_width=800, vae_block_size=32)
            payload.update(resolution_tier="1600x1600")
            readout = client.post("/api/output-size", json=payload).json()
            self.assertEqual(readout["adjusted_from"], "1600x1600")
            self.assertEqual(readout["resolution"], "800x800")
            self.assertEqual(service._prepare_settings(self.session, payload)[0]["resolution"], "800x800")
            self.session.submit_task.assert_not_called()

    def test_output_size_custom_margins_and_saved_limits(self):
        model = self.session.get_model_def.return_value
        model.update(vae_block_size=32, max_height=400, inpaint_support=True)
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            src = service.upload_attachment("guide.png", _png_bytes((100, 100)))
            payload = dict(model_type="example", task_name="Outpaint image", video_outpaint_mode="margins",
                           video_outpaint_margins="0 0 50 50", attachments={"image_guide": src["path"]})
            for native in [True, False]:
                model["video_guide_outpainting"] = [1] if native else []
                before = list(service.uploads_dir().iterdir())
                readout = service.preview_output(payload)
                self.assertEqual(before, list(service.uploads_dir().iterdir()))
                self.assertEqual(readout["resolution"], "800x384")
                settings = service._prepare_settings(self.session, payload)[0]
                self.assertEqual(settings["resolution"], readout["resolution"])
            exact = dict(model_type="example", resolution_tier="991x623")
            out = service.preview_output(exact)
            self.assertEqual(out["resolution"], "608x384")
            self.assertEqual(out["adjusted_from"], "991x623")
            with self.assertRaisesRegex(ValueError, "Invalid saved"):
                service.preview_output(dict(exact, resolution_tier="8192x8192"))

    def test_progress_phase_cancellation_and_preview_deduplication(self):
        job = dict(id="x", status="queued", phase="queued", progress=0, created_at=0)
        self.service._jobs["x"] = job
        callbacks = self.service._job_callbacks("x", "video")
        events = []
        self.service.subscribe(events.append)
        for pct in (60, 40):
            callbacks.on_progress(SimpleNamespace(phase="infer", status="Working", progress=pct))
        self.assertEqual(job["progress"], 60)
        callbacks.on_progress(SimpleNamespace(phase="decode", progress=12))
        self.assertEqual(job["progress"], 12)
        for _ in range(3):
            callbacks.on_preview(SimpleNamespace(video=b"clip"))
        self.assertEqual(sum(e["type"] == "preview" for e in events), 1)
        self.service.cancel_job("x")
        snapshot = dict(job)
        callbacks.on_progress(SimpleNamespace(phase="infer", status="Working", progress=85))
        self.assertEqual(job, snapshot)
        self.assertEqual(job["status_text"], "Cancelling…")

    @patch("plugins.studio.service.threading.Thread")
    def test_empty_prompt_clears_factory_and_preset_defaults(self, thread):
        self.session.get_default_settings.return_value = {
            "prompt": "factory demo prompt",
            "negative_prompt": "factory negative",
            "num_inference_steps": 8,
            "guidance_scale": 1,
        }
        self.session.get_model_settings.return_value = {
            "content": {"prompt": "preset prompt", "negative_prompt": "preset negative", "guidance_scale": 3}
        }
        self.service.generate({
            "model_type": "example",
            "preset_id": "builtin:demo",
            "prompt": "",
            "negative_prompt": "",
        })
        submitted = self.session.submit_task.call_args.args[0]
        self.assertEqual(submitted["prompt"], "")
        self.assertEqual(submitted["negative_prompt"], "")

    def test_slow_preview_consumer_gets_latest_clip_and_completion(self):
        service = self.service
        endpoint = next(r.endpoint for r in create_app(service).routes if r.path == "/api/events")

        async def run():
            delivered = []
            finished = asyncio.Event()

            class SlowSocket:
                async def accept(self):
                    pass

                async def iter_text(self):
                    service.publish(dict(type="preview", id="a", video="first"))
                    await finished.wait()
                    yield ""

                async def send_text(self, message):
                    delivered.append(json.loads(message))
                    if len(delivered) == 1:
                        for i in range(20):
                            service.publish(dict(type="preview", id="a", video=str(i)))
                        service.publish(dict(type="job", job=dict(id="a", status="done")))
                        await asyncio.sleep(0)
                    elif delivered[-1]["type"] == "job":
                        finished.set()

            await asyncio.wait_for(endpoint(SlowSocket()), timeout=3)
            self.assertEqual([msg.get("video") for msg in delivered], ["first", "19", None])
            self.assertEqual(delivered[-1]["job"]["status"], "done")

        asyncio.run(run())

    def test_video_and_image_outpaint_mediaflow_parity(self):
        h3_def = {
            "metadata": {"main_output": ["video"], "media_inputs": {"video": {"control": True}}},
            "video_guide_outpainting": [0],
            "guide_custom_choices": {"choices": [["In-Context Guide", "VU"], ["Denoise Control Video", "GV"]]},
            "audio_prompt_type_sources": {"selection": ["", "AS", "KS"]},
            "frames_minimum": 17,
            "frames_steps": 4,
        }
        self.session.get_model_def.return_value = h3_def
        self.session.get_default_settings.return_value = {
            "denoising_strength": 0.65,
            "force_fps": "",
            "custom_settings": {"h3_mask_mode": "shared_timestep"},
        }
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            client = TestClient(create_app(service))
            guide = service.upload_attachment("clip.mp4", b"video")
            payload = {
                "model_type": "h3",
                "task_name": "Outpaint a video",
                "video_outpaint_mode": "ratio",
                "video_outpaint_ratio": "1:1",
                "video_outpaint_margins": "0 0 50 50",
                "prompt": "",
                "attachments": {"video_guide": guide["path"]},
            }
            with patch.object(service, "_probe_video_guide", return_value=(49, True)):
                readout = client.post("/api/output-size", json=payload).json()
                s_audio, _, _ = service._prepare_settings(self.session, payload)
            self.assertEqual(readout["video_length"], 49)
            self.assertEqual(s_audio["video_length"], 49)
            self.assertEqual(s_audio["video_prompt_type"], "GV")
            self.assertEqual(s_audio["denoising_strength"], 1.0)
            self.assertEqual(s_audio["force_fps"], "control")
            self.assertEqual(s_audio["audio_prompt_type"], "K")
            self.assertEqual(s_audio["custom_settings"]["h3_mask_mode"], "grouped_rows")
            self.assertEqual(s_audio["prompt"], "generate a video")

            with patch.object(service, "_probe_video_guide", return_value=(49, False)):
                s_silent, _, _ = service._prepare_settings(self.session, {**payload, "prompt": "keep prompt"})
            self.assertNotIn("audio_prompt_type", s_silent)
            self.assertEqual(s_silent["prompt"], "keep prompt")

            img_def = {
                "metadata": {"main_output": ["image"], "media_inputs": {"image": {"control": True}}},
                "video_guide_outpainting": [1, 2],
                "guide_custom_choices_image": {"choices": [["Control", "VG"]]},
            }
            src = service.upload_attachment("still.png", _png_bytes((64, 64)))
            self.session.get_model_def.return_value = img_def
            self.session.get_default_settings.return_value = {"denoising_strength": 0.5}
            s_img, _, _ = service._prepare_settings(self.session, {
                "model_type": "ltx_img",
                "task_name": "Outpaint image",
                "video_outpaint_mode": "ratio",
                "video_outpaint_ratio": "1:1",
                "video_outpaint_margins": "0 0 50 50",
                "prompt": "",
                "attachments": {"image_guide": src["path"]},
            })
            self.assertEqual(s_img["denoising_strength"], 1.0)
            self.assertEqual(s_img["prompt"], "generate an image")

    def test_upscale_routes_and_limits(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            guide = service.upload_attachment("portrait.png", _png_bytes((320, 480)))
            md = self.session.get_model_def.return_value
            md["metadata"]["media_inputs"] = {"image": {"reference": True}}
            md["image_ref_choices"] = {"choices": [["Original", "KI"], ["Selected", "I"]]}
            md["guide_preprocessing"] = {"selection": ["V"]}
            data = dict(model_type="edit", task_name="AI Upscale", upscale_scale=2,
                        attachments={"image_guide": guide["path"], "image_mask": "stale.png"},
                        upscale_preserve=["style"], prompt="Retain ink.")
            settings, _, _ = service._prepare_settings(self.session, data)
            self.assertEqual(settings["resolution"], "640x960")
            self.assertEqual(settings["image_refs"], [guide["abs_path"]])
            self.assertEqual(settings["video_prompt_type"], "I")
            self.assertNotIn("image_guide", settings)
            self.assertEqual(service.preview_prompt(data)["prompt"], settings["prompt"])
            self.assertIn("art style", settings["prompt"])
            self.assertNotIn("facial identity", settings["prompt"])
            self.assertIn("Retain ink.", settings["prompt"])
            md["matting"] = True
            with self.assertRaisesRegex(ValueError, "selected-size"):
                service.preview_output(data)
            md["matting"] = False
            md["guide_preprocessing"]["selection"].append("VG")
            self.session.get_default_settings.return_value["denoising_strength"] = 1
            settings, _, _ = service._prepare_settings(self.session, data)
            self.assertEqual(settings["video_prompt_type"], "VG")
            self.assertEqual(settings["denoising_strength"], 0.30)
            self.assertEqual(settings["image_guide"], guide["abs_path"])
            self.assertNotIn("image_refs", settings)
            md["max_width"] = 512
            plan = service.preview_output(data)
            self.assertIn("512x768", plan["warnings"][0])
            settings, _, _ = service._prepare_settings(self.session, data)
            self.assertEqual(settings["resolution"], "640x960")
            large = service.preview_output(dict(data, upscale_scale=20, upscale_tiled=True))
            self.assertGreater(large["count"], 64)
            self.assertEqual(large["resolution"], "6400x9600")
            self.assertGreaterEqual(len(large["warnings"]), 2)
            with self.assertRaisesRegex(ValueError, "scale"):
                service.preview_output(dict(data, upscale_scale=1))
            with TestClient(create_app(service)) as client:
                response = client.post("/api/output-size", json=dict(data, upscale_scale=1.5))
                self.assertEqual(response.json()["resolution"], "480x720")
                self.assertFalse(response.json()["warnings"])
                response = client.post("/api/output-size", json=dict(data, upscale_scale=5))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["resolution"], "1600x2400")
                self.assertTrue(response.json()["warnings"])
            md["guide_preprocessing"]["selection"] = ["DV"]
            md["image_ref_choices"]["choices"].pop()
            with self.assertRaisesRegex(ValueError, "selected-size"):
                service.preview_output(data)

    @patch("plugins.studio.service.threading.Thread")
    def test_upscale_tiles_and_cancel(self, thread):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            guide = service.upload_attachment("test.png", _png_bytes((384, 384)))
            md = self.session.get_model_def.return_value
            md.update(guide_preprocessing={"selection": ["V"]}, max_width=512, max_height=512)
            data = dict(model_type="edit", task_name="AI Upscale", upscale_scale=2,
                        attachments={"image_guide": guide["path"]}, upscale_tiled=True)
            self.assertEqual(service.preview_output(data)["count"], 4)
            events = []
            service.subscribe(events.append)
            def submit(settings, callbacks):
                callbacks.on_progress(SimpleNamespace(progress=50))
                if self.session.submit_task.call_count == 1:
                    callbacks.on_preview(SimpleNamespace(image=Image.new("RGB", (64, 64), "lime")))
                self.assertEqual(settings["resolution"], "512x512")
                target = Path(directory) / (settings["output_filename"] + ".png")
                with Image.open(settings["image_guide"]) as img:
                    self.assertEqual(img.size, (512, 512))
                Image.new("RGB", (512, 512), (self.session.submit_task.call_count * 40, 0, 0)).save(target)
                return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(target)]))
            self.session.submit_task.side_effect = submit
            for cancel in (True, False):
                job = service.generate(data)["jobs"][0]
                if cancel:
                    service.cancel_job(job["id"])
                service._watch_job(*thread.call_args.kwargs["args"])
                self.assertEqual(service._jobs[job["id"]]["status"], "cancelled" if cancel else "done")
            self.assertEqual(self.session.submit_task.call_count, 4)
            self.assertEqual(len(list(Path(directory).glob("*.png"))), 1)
            result = Path(service._jobs[job["id"]]["outputs"][0])
            restored = service.image_settings(result.name, str(result.stat().st_mtime_ns))
            self.assertEqual(restored["task"], "AI Upscale")
            self.assertEqual(restored["model_type"], "edit")
            self.assertEqual(restored["resolution"], "768x768")
            self.assertEqual(restored["attachments"]["image_guide"]["path"], guide["path"])
            self.assertTrue(restored["upscale_tiled"])
            self.assertGreaterEqual(restored["seed"], 0)
            self.assertEqual(restored["seed"], self.session.submit_task.call_args.args[0]["seed"])
            with Image.open(result) as img:
                self.assertEqual(img.size, (768, 768))
                self.assertEqual(img.getpixel((0, 0))[0], 40)
                self.assertEqual(img.getpixel((767, 767))[0], 160)
                self.assertTrue(40 < img.getpixel((384, 0))[0] < 80)
            self.assertFalse(list(Path(directory).glob(".studio-tiles-*")))
            frames = [event for event in events if event["type"] == "preview"]
            self.assertEqual(len(frames), 9)  # four outlines, one native frame, four completed crops
            self.assertTrue(all(event["id"] == job["id"] for event in frames))
            def pixel(index, point):
                with Image.open(io.BytesIO(base64.b64decode(frames[index]["image"].split(",")[1]))) as frame:
                    self.assertEqual(frame.size, (768, 768))
                    return frame.getpixel(point)
            self.assertGreater(pixel(1, (100, 100))[1], 240)
            self.assertAlmostEqual(pixel(3, (100, 100))[0], 40, delta=3)
            self.assertAlmostEqual(pixel(-1, (710, 710))[0], 160, delta=3)
            progress = [e["job"]["progress"] for e in events if e["type"] == "job" and e["job"]["status"] == "running"]
            self.assertEqual(progress, [0, 12, 25, 37, 50, 62, 75, 87])

    def test_ai_upscale_high_resolution_model_budget(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            guide = service.upload_attachment("square.png", _png_bytes((896, 896)))
            md = self.session.get_model_def.return_value
            md.update(guide_preprocessing={"selection": ["V"]}, resolution_budget="4480x4480", vae_block_size=32)
            data = dict(model_type="edit", task_name="AI Upscale", upscale_scale=5,
                        attachments={"image_guide": guide["path"]})
            plan = service.preview_output(data)
            self.assertEqual(plan["resolution"], "4480x4480")
            self.assertEqual(plan["warnings"], [])
            self.assertEqual(plan["upscale_limits"]["pixels"], 4480**2)
            self.assertIsNone(plan["upscale_limits"]["width"])
            self.session.list_model_metadata.return_value = [dict(md["metadata"], model_type="edit")]
            self.assertEqual(service.list_catalog()["models"][0]["upscale_limits"], plan["upscale_limits"])
            self.assertIn("4480x4480", service.preview_output(dict(data, upscale_scale=6))["warnings"][0])
            md.update(max_width=4096)
            self.assertTrue(service.preview_output(data)["warnings"])
            self.assertFalse(service.preview_output(dict(data, upscale_tiled=True))["warnings"])
            md.update(max_width=12288, resolution_budget=12288 * 1024)
            wide = service.upload_attachment("wide.png", _png_bytes((2304, 256)))
            plan = service.preview_output(dict(data, upscale_scale=4, attachments={"image_guide": wide["path"]}))
            self.assertEqual(plan["resolution"], "9216x1024")
            self.assertFalse(plan["warnings"])

    def test_viggle_character_swap_order_settings_and_restore(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            md = self.session.get_model_def.return_value
            md.update(qwen21_variant="viggle_image_swap", resolution_budget="1024x1024",
                      image_ref_choices={"choices": [["Picture then sheets", "KI"]]})
            md["metadata"]["media_inputs"] = {"image": {"reference": True}}
            src = service.upload_attachment("scene.png", _png_bytes((640, 480)))
            sheet = service.upload_attachment("sheet.png", _png_bytes((768, 512)))
            refs = [src["path"], sheet["path"]]
            data = dict(model_type="swap", task_name="Character Swap", prompt="Replace the person on the left.",
                        quality="high", attachments={"image_refs": refs, "image_mask": "old.png"})
            settings, _, _ = service._prepare_settings(self.session, data)
            self.assertEqual(settings["image_refs"], [src["abs_path"], sheet["abs_path"]])
            self.assertEqual(settings["video_prompt_type"], "KI")
            self.assertGreater(int(settings["resolution"].split("x")[0]), 640)
            self.assertEqual(settings["sample_solver"], "viggle_v02")
            self.assertEqual(settings["num_inference_steps"], 6)
            self.assertEqual(settings["guidance_scale"], 1)
            self.assertNotIn("image_mask", settings)
            with self.assertRaisesRegex(ValueError, "character sheet"):
                service._prepare_settings(self.session, dict(data, attachments={"image_refs": refs[:1]}))
            with self.assertRaisesRegex(ValueError, "compatible model"):
                service._prepare_settings(self.session, dict(data, task_name="AI Edit"))
            result = Path(directory) / "swap.png"
            result.write_bytes(_png_bytes())
            result.with_suffix(".json").write_text(json.dumps({"type": "WanGP", **settings}))
            service._save_sources(result, {"edit_task": "Character Swap", "image_refs": refs})
            restored = service.image_settings(result.name, str(result.stat().st_mtime_ns))
            self.assertEqual(restored["task"], "Character Swap")
            self.assertEqual([r["path"] for r in restored["attachments"]["image_refs"]], refs)

    @patch("plugins.studio.service.threading.Thread")
    def test_single_upscale_restore(self, thread):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            md = self.session.get_model_def.return_value
            md.update(image_ref_choices={"choices": [["Reference", "I"]]})
            md["metadata"]["media_inputs"] = {"image": {"reference": True}}
            src = service.upload_attachment("scene.png", _png_bytes((320, 320)))
            data = dict(model_type="edit", task_name="AI Upscale", prompt="Keep ink.", seed=42,
                        upscale_scale=2.5, upscale_detail="faithful", upscale_preserve=["style"],
                        attachments={"image_guide": src["path"]})
            result = Path(directory) / "single.png"
            result.write_bytes(_png_bytes((800, 800)))
            self.session.submit_task.return_value.result.return_value = SimpleNamespace(
                success=True, generated_files=[str(result)])
            service.generate(data)
            submitted = self.session.submit_task.call_args.args[0]
            result.with_suffix(".json").write_text(json.dumps(dict(submitted, type="WanGP")))
            service._watch_job(*thread.call_args.kwargs["args"])
            restored = service.image_settings(result.name, str(result.stat().st_mtime_ns))
            self.assertEqual(restored["task"], "AI Upscale")
            self.assertFalse(restored["upscale_tiled"])
            for key in ("seed", "prompt", "upscale_scale", "upscale_detail", "upscale_preserve"):
                self.assertEqual(restored[key], data[key])
            self.assertEqual(list(restored["attachments"]), ["image_guide"])
            self.assertEqual(restored["attachments"]["image_guide"]["path"], src["path"])

    def test_reference_limits_and_presets(self):
        from plugins.studio.service import _editor, PRESET_MEDIA_KEYS
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            md = self.session.get_model_def.return_value
            md.update(image_ref_choices={"choices": [["Reference", "I"]]})
            meta = md["metadata"]
            meta["media_inputs"] = {"image": {"reference": True}}
            for arch, limit in (("ming_image_0_1_design", 1), ("flux_dev_uso", 3),
                                ("krea2_raw_edit", 2), ("minimax_p_h3_image", 8), ("qwen_image_21_7B", 10),
                                ("flux_dev_kontext", 16), ("qwen_image_edit_20B", 16)):
                self.assertEqual(_editor(dict(md, architecture=arch), meta)["limit"], limit)
            md["image_ref_choices"]["choices"][0][0] = "Ordered Reference Images (up to 4)"
            self.assertEqual(_editor(md, meta)["limit"], 4)
            meta["media_inputs"]["image"]["max_references"] = 2
            self.assertEqual(_editor(md, meta)["limit"], 2)
            image = service.upload_attachment("source.png", _png_bytes((320, 320)))["path"]
            stale = dict.fromkeys(PRESET_MEDIA_KEYS, "stale")
            stale.update(audio_prompt_type="A", image_prompt_type="SE", video_prompt_type="VA")
            self.session.get_model_settings.return_value = {"content": dict(stale, custom_settings={"style": "ink"})}
            for task in ("AI Edit", "Edit with references", "AI Upscale", "Remove Background"):
                md["matting"] = task == "Remove Background"
                data = dict(model_type="edit", task_name=task, prompt="Adjust", preset_id="demo",
                            attachments={"image_refs": [image]})
                if task == "AI Upscale":
                    data["attachments"] = {"image_guide": image}
                elif not md["matting"]:
                    with self.assertRaisesRegex(ValueError, "(up to|at most) 2"):
                        service._prepare_settings(self.session, dict(data, attachments={"image_refs": [image]*3}))
                settings = service._prepare_settings(self.session, data)[0]
                self.assertFalse(settings.get("audio_prompt_type"))
                self.assertEqual(set(settings) & PRESET_MEDIA_KEYS, {"image_refs"})
                self.assertEqual(settings["custom_settings"]["style"], "ink")
                if md["matting"]:
                    self.assertEqual(settings["custom_settings"]["rgba"], "Enabled")

    def test_editor_routes_and_specialists(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            md = self.session.get_model_def.return_value
            md.update(image_ref_choices={"choices": [["Main", "KI"], ["Reference", "I"]]}, architecture="fibo2_edit_turbo")
            md["metadata"]["media_inputs"] = {"image": {"reference": True}}
            image = service.upload_attachment("source.png", _png_bytes((512, 320)))["path"]
            data = dict(model_type="editor", task_name="AI Edit", prompt="Change the sky", attachments={"image_refs": [image]})
            def settings(task, refs=None):
                request = dict(data, task_name=task, attachments={"image_refs": refs or [image]})
                prepared = service._prepare_settings(self.session, request)[0]
                self.assertEqual(service.preview_prompt(request)["prompt"], prepared["prompt"])
                return prepared
            self.assertEqual(settings("AI Edit")["resolution"], "512x320")
            with self.assertRaisesRegex(ValueError, "style reference"):
                settings("Style Transfer")
            self.assertIn("style of image 2", settings("Style Transfer", [image, image])["prompt"])
            with self.assertRaisesRegex(ValueError, "up to 4"):
                settings("AI Edit", [image]*5)
            md["matting"] = True
            self.session.get_default_settings.return_value["prompt"] = "Fixed matte instruction"
            matte = settings("Remove Background")
            self.assertEqual(matte["custom_settings"]["rgba"], "Enabled")
            self.assertEqual(matte["resolution"], "512x320")
            self.assertEqual(matte["prompt"], "Fixed matte instruction")
            md.pop("matting")
            md["architecture"] = "ming_image_0_1_design_layer"
            self.assertEqual(settings("Layer Decomposition")["video_prompt_type"], "KI")
            md.update(architecture="qwen_image_layered_20B", guide_preprocessing={"selection": ["V"]},
                      specialities=[{"name": "layer decomposition"}], image_ref_choices=None)
            md["metadata"]["media_inputs"] = {}
            layers = settings("Layer Decomposition")
            self.assertEqual(layers["resolution"], "512x320")
            self.assertIn("image_guide", layers)
            self.assertNotIn("image_refs", layers)
            md.pop("specialities")
            self.assertEqual(settings("AI Edit")["video_prompt_type"], "V")
            data.update(prompt="Use image 1", prompt_raw="Use @Image1",
                        image_ref_meta=[{"uid":"original"}],
                        prompt_parts={"authored":"Use @Image1", "bindings":{"1":"original"}})
            self.assertIn("image_guide", settings("AI Edit"))

    def test_source_framing_and_manual_override(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            md = self.session.get_model_def.return_value
            md.update(resolution_budget="2048x2048", inpaint_support=True,
                      guide_preprocessing={"selection": ["V"]},
                      image_ref_choices={"choices": [["Selected", "I"], ["Original", "KI"]]})
            md["metadata"]["media_inputs"] = {"image": {"reference": True}}
            guide = service.upload_attachment("portrait.png", _png_bytes((512, 768)))["path"]
            for task in ("Image to image", "Inpaint", "Edit with references"):
                refs = {"image_refs": [guide]} if task == "Edit with references" else {"image_guide": guide}
                if task == "Inpaint":
                    refs["image_mask"] = guide
                data = dict(model_type="model", task_name=task, image_framing="source", attachments=refs)
                preview = service.preview_output(data)
                settings, _, _ = service._prepare_settings(self.session, data)
                self.assertEqual(preview["resolution"], "512x768")
                self.assertEqual(settings["resolution"], preview["resolution"])
                if task == "Edit with references":
                    self.assertEqual(settings["video_prompt_type"], "KI")
                model_size = service.preview_output(dict(data, image_framing="model"))["resolution"]
                w, h = map(int, model_size.split("x"))
                self.assertLess(w, h)
                self.assertGreater(w, 512)
                self.assertLessEqual(w * h, 2048**2)
                manual = service.preview_output(dict(data, image_framing="manual", resolution_tier="800x400"))
                self.assertEqual(manual["resolution"], "800x400")
                with self.assertRaisesRegex(ValueError, "source image"):
                    service.preview_output(dict(data, attachments={}))

    def test_crop_resize_preserves_alpha_and_reports_dimensions(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            src = Path(directory) / "transparent.png"
            Image.new("RGBA", (96, 64), (150, 0, 30, 120)).save(src)
            client = TestClient(create_app(service))
            params = dict(path=src.name, revision=str(src.stat().st_mtime_ns), x=0, y=0, width=90, height=60)
            for dims, expected in ((dict(output_width=45), (45, 30)), (dict(output_height=120), (180, 120)),
                                   (dict(output_width=60, output_height=60), (60, 60))):
                res = client.post("/api/gallery/crop", json={**params, **dims})
                self.assertEqual(res.status_code, 200, res.text)
                with Image.open(service.resolve_safe_file(res.json()["path"])) as saved:
                    self.assertEqual(saved.size, expected)
                    self.assertEqual(saved.getpixel((0, 0))[3], 120)
            self.assertEqual(client.post("/api/gallery/crop", json=dict(params, output_width=100000)).status_code, 400)
            items = {item["name"]: item for item in service.list_gallery()}
            self.assertEqual(items[src.name]["dimensions"], "96x64")
            self.assertEqual(items[res.json()["name"]]["dimensions"], "60x60")

    def test_processor_download_indicators(self):
        from postprocessing import spatial_upsamplers, temporal_upsamplers
        inventory = Mock()
        inventory.query_checkpoint_inventory.return_value = [
            {"download_defs": [{"fileList": [["unrelated-studio-test.safetensors"]]}]},
            {"name": "Test Processor", "download_defs": [{"fileList": [["missing-studio-test.safetensors"]]}]},
        ]
        with patch.object(spatial_upsamplers, "upsampler_handlers", return_value=[inventory]), \
             patch.object(temporal_upsamplers, "upsampler_handlers", return_value=[], create=True):
            self.assertFalse(self.service._download_needed("Lanczos"))
            self.assertIsNone(self.service._download_needed("Unknown processor"))
            self.assertTrue(self.service._download_needed("Test Processor"))

    def test_video_source_framing_duration_bounds_and_warnings(self):
        from shared.tinyvae.media import encode_video

        clip = encode_video([Image.new("RGB", (96, 160), c) for c in ("red", "blue", "green")] * 11, 16, lambda: False)
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            md = self.session.get_model_def.return_value
            md.update(
                metadata={"main_output": ["video"], "media_inputs": {"image": {"start": True}, "video": {"control": True}}},
                resolution_budget="1280x720",
                fps=16,
                frames_minimum=17,
                frames_steps=4,
                frames_selection_maximum=81,
                guide_custom_choices={"choices": [["Control", "VG"]]},
            )
            portrait = service.upload_attachment("portrait.png", _png_bytes((512, 768)))["path"]
            anim = service.preview_output({
                "model_type": "example", "task_name": "Animate an image", "image_framing": "source",
                "attachments": {"image_start": portrait},
            })
            self.assertEqual(anim["resolution"], "512x768")
            self.assertEqual(anim["source"], "512x768")
            anim_manual = service.preview_output({
                "model_type": "example", "task_name": "Animate an image", "image_framing": "manual",
                "aspect": "16:9", "resolution_tier": "720p", "attachments": {"image_start": portrait},
            })
            self.assertTrue(any("differs from source" in w for w in anim_manual.get("warnings", [])))

            vid = service.upload_attachment("portrait_clip.mp4", clip.video)
            self.assertEqual(vid["dimensions"], "96x160")
            self.assertGreater(vid["duration_s"], 1.5)
            edit_auto = service.preview_output({
                "model_type": "example", "task_name": "Edit a video", "image_framing": "source",
                "duration_mode": "auto", "attachments": {"video_guide": vid["path"]},
            })
            self.assertEqual(edit_auto["resolution"], "96x160")
            self.assertEqual(edit_auto["video_length"], 33)

            edit_diff = service.preview_output({
                "model_type": "example", "task_name": "Edit a video", "image_framing": "source",
                "duration_mode": "manual", "duration_s": 5.0, "attachments": {"video_guide": vid["path"]},
            })
            self.assertTrue(any("Output length" in w for w in edit_diff.get("warnings", [])))

            clamped = service.preview_output({
                "model_type": "example", "task_name": "Text to video", "duration_mode": "manual", "duration_s": 15.0,
            })
            self.assertEqual(clamped["video_length"], 81)
            self.assertTrue(any("exceeds model max" in w for w in clamped.get("warnings", [])))

            md.update(fps="control", video_length_locked=49)
            locked = service.preview_output({
                "model_type": "example", "task_name": "Text to video", "duration_mode": "manual", "duration_s": 5.0,
            })
            self.assertEqual(locked["video_length"], 49)
            self.assertEqual(locked["video_length_locked"], 49)

    def test_audio_recreate_duration_and_sampling(self):
        md = dict(metadata=dict(main_output=["audio"], name="Speech"), architecture="zonos3_mini",
                  duration_slider=dict(min=4, max=300, increment=1))
        self.session.get_model_def.return_value = md
        self.session.get_default_settings.return_value = dict(top_k=80, top_p=.69)
        raw = dict(type="WanGP", model_type="voice", prompt="Hello", duration_seconds=5.167, top_k=78)
        with TemporaryDirectory() as folder, patch("plugins.studio.service.read_media_settings", return_value=raw):
            service = StudioService(session_override=self.session, outputs_dir_override=folder)
            path = Path(folder, "voice.wav")
            path.touch()
            revision = str(path.stat().st_mtime_ns)
            self.assertEqual(service.image_settings(path.name, revision)["duration_s"], 5)
            service._save_sources(path, dict(audio_duration=9, audio_fields=dict(top_p=.66, top_k=71)))
            saved = service.image_settings(path.name, revision)
            self.assertEqual(saved["duration_s"], 9)
            self.assertEqual(saved["fields"], dict(top_k=78, top_p=.66))

    def test_audio_catalog_parity(self):
        from plugins.studio.api import GenerateRequest
        md = dict(metadata=dict(main_output=["audio"], name="Speech"), architecture="fish_drama3",
                  no_lora=True, temperature=True, temperature_slider={"end": 2},
                  model_modes={"choices": [("Auto", 0)], "default": 0},
                  custom_settings=[dict(id="save_score", type="dropdown", choices=[("Off", 0), ("ABC", 1)])])
        self.session.get_model_def.return_value = md
        self.session.get_default_settings.return_value = dict(model_mode=None, temperature=1.7, top_p=.95,
            flow_shift=1, denoising_strength=1, cfg_star_switch=0, custom_settings={"save_score": 0})
        def prepare(**changes):
            request = GenerateRequest(model_type="test", task_name="Text to speech", prompt="Hello",
                                      advanced_overrides=changes)
            return self.service._prepare_settings(self.session, request.model_dump())[0]
        settings = prepare(save_score=1, top_p=.8, temperature=2)
        self.assertEqual(settings["custom_settings"]["save_score"], 1)
        self.assertEqual((settings["model_mode"], settings["top_p"]), (0, .8))
        for change in (dict(save_score=2), dict(temperature=.09), dict(temperature=2.1),
                       dict(flow_shift=1), dict(denoising_strength=.5), dict(cfg_star_switch=1)):
            with self.assertRaises(ValueError):
                prepare(**change)
        md.update(first_block_cache=True, spectrum_cache=True, skip_steps_multiplier_choices=[("Balanced", .08)])
        self.assertEqual(prepare(skip_steps_cache_type="first_block", skip_steps_multiplier=.08)["skip_steps_multiplier"], .08)
        for change in (dict(skip_steps_cache_type="tea"), dict(skip_steps_multiplier=.2), dict(skip_steps_start_step_perc=101)):
            with self.assertRaises(ValueError):
                prepare(**change)
        md["architecture"] = "nemotron_transcribe"
        with self.assertRaisesRegex(ValueError, "Transcription"):
            prepare()

    def test_audio_voice_and_defaults(self):
        from plugins.studio.api import GenerateRequest
        md = dict(metadata=dict(main_output=["audio"], name="Speech"), no_lora=True,
                  alt_prompt={"label": "Voice instruction"},
                  model_modes={"choices": [("Auto", "auto"), ("Second", "second")], "default": "auto"},
                  inference_steps=False, temperature=True, top_k_slider=True, top_p_slider=True,
                  pause_between_sentences=True, duration_slider=dict(min=0, max=60, increment=.5))
        self.session.get_model_def.return_value = md
        self.session.get_default_settings.return_value = dict(num_inference_steps=1, temperature=.8, top_k=30,
            top_p=.8, pause_seconds=.2, negative_prompt="noise", alt_prompt="sample")
        def prepare(**args):
            req = GenerateRequest(model_type="voice", prompt="Hello", quality="fast", **args)
            return self.service._prepare_settings(self.session, req.model_dump())[0]
        with self.assertRaisesRegex(ValueError, "description"):
            prepare()
        for mode in ("auto", "second"):
            result = prepare(alt_prompt="warm", model_mode=mode, audio_duration=0,
                             advanced_overrides=dict(temperature=.9, top_k=20, top_p=.7, pause_seconds=.3))
            self.assertEqual((result["prompt"], result["alt_prompt"], result["model_mode"]), ("Hello", "warm", mode))
            self.assertEqual(result["duration_seconds"], 0)
            self.assertNotIn("num_inference_steps", result)
            self.assertNotIn("negative_prompt", result)
            self.assertEqual(result["top_k"], 20)
        for args in (dict(model_mode="unknown"), dict(audio_duration=.3)):
            with self.assertRaises(ValueError):
                prepare(alt_prompt="warm", **args)
        with patch("plugins.studio.service._profile", return_value=dict(negative_prompt="preset", alt_prompt="warm")):
            for preset in ("", "p"):
                for negative in (None, "", "edited"):
                    result = prepare(preset_id=preset, alt_prompt="warm", negative_prompt=negative, audio_duration=.5)
                    self.assertEqual(result.get("negative_prompt"), negative if negative is not None else "preset" if preset else None)

    def test_audio_source_roles(self):
        md = dict(metadata=dict(main_output=["audio"]), no_lora=True, audio_scale_name="Edit Noise Level",
                  duration_slider=dict(min=1, max=240, increment=1),
                  custom_guide=dict(file_types=[".abc"], audio_prompt_type="1"))
        self.session.get_model_def.return_value = md
        self.session.get_default_settings.return_value = dict(audio_scale=.9, duration_seconds=60,
            custom_settings=dict(inpaint_start_seconds=0, inpaint_end_seconds=2))
        with TemporaryDirectory() as folder:
            service = StudioService(session_override=self.session, outputs_dir_override=folder)
            Path(folder, "source.wav").write_bytes(b"test")
            score = service.upload_attachment("song.abc", b"X:1\nK:C\nC")["path"]
            files = dict(audio_guide="source.wav", audio_guide2="source.wav", audio_guide3="source.wav", custom_guide=score)
            def prepare(code, inputs, **extra):
                return service._prepare_settings(self.session, dict(model_type="song", prompt="Lyrics",
                    audio_prompt_type=code, attachments=inputs, **extra))[0]
            for code in ("A", "B", "AB", "ABD", "A2", "AB2", "ABD2", "AE", "AI", "AC", "1", "12", "0", "2"):
                md["audio_prompt_type_sources"] = dict(selection=["", code])
                result = prepare(code, files)
                expected = {slot for flag, slot in zip("ABD1", files) if flag in code}
                self.assertEqual(set(result).intersection(files), expected)
                self.assertEqual(result["audio_prompt_type"], code)
                for slot in expected:
                    with self.assertRaises(ValueError):
                        prepare(code, {k:v for k,v in files.items() if k != slot})
                if code == "AE":
                    self.assertEqual(result["audio_scale"], .9)
                    self.assertEqual(prepare(code, files, audio_scale=0)["audio_scale"], 0)
                    with self.assertRaises(ValueError):
                        prepare(code, files, audio_scale=2)
            md.update(audio_prompt_type_custom_option=dict(flag="0", label="Remove Unexpected Words"),
                      audio_prompt_type_sources=dict(selection=["", "A", "AB", "ABD"]))
            self.session.get_default_settings.return_value.update(guidance_scale=2.5, audio_guidance_scale=1.5, alt_scale=0)
            self.assertEqual(prepare("ABD0", files, advanced_overrides=dict(audio_guidance_scale=2, alt_scale=.5))["audio_prompt_type"], "ABD0")
            with self.assertRaises(ValueError):
                prepare("A0", files, advanced_overrides=dict(guidance_scale=0))

    def test_music_parameters(self):
        from plugins.studio.service import _classify_media_type, _capabilities_for
        meta = dict(main_output=["audio"], name="Voice in song")
        tags = dict(group="music", alt_prompt={"label": "Keywords / Tags"})
        self.assertTrue(_capabilities_for(tags, meta)["music_text"])
        self.assertFalse(_capabilities_for(dict(group="music"), meta)["music_text"])
        md = dict(metadata=meta, alt_prompt={"label":"Music Style"}, no_lora=True,
                  audio_prompt_type_sources={"selection":["0","A"]}, duration_slider={"min":5,"max":60})
        self.assertEqual(_classify_media_type(md, meta), "audio")
        self.assertEqual(_classify_media_type({}, dict(main_output=["audio"], name="media sounds")), "audio")
        self.session.get_model_def.return_value = md
        payload = dict(model_type="song", task_name="Music", prompt="Lyrics", alt_prompt="Jazz", audio_duration=20)
        with patch("plugins.studio.service.threading.Thread"):
            self.service.generate(payload)
            self.assertEqual(self.session.submit_task.call_args.args[0]["audio_prompt_type"], "0")
            with self.assertRaises(ValueError):
                self.service.generate(dict(payload, audio_duration=90))

    def test_video_cut(self):
        import time
        from shared.utils.media_settings import has_wangp_settings, read_media_settings
        with TemporaryDirectory() as folder:
            service = StudioService(session_override=self.session, outputs_dir_override=folder)
            path = Path(folder) / "source.mp4"
            subprocess.run([service._ffmpeg_bin(), "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=128x96:rate=10", "-f", "lavfi", "-i", "sine=frequency=440",
                            "-t", "2", "-c:v", "libx264", "-c:a", "aac", str(path)], check=True)
            before = path.read_bytes()
            path.with_suffix(".json").write_text(json.dumps(dict(type="WanGP", model_type="example", seed=42)))
            client = TestClient(create_app(service))
            spec = dict(path=path.name, revision=str(path.stat().st_mtime_ns), x=10, y=8, width=64, height=64,
                        output_width=80, output_height=80, start=0.5, end=1.5)
            for bad in [dict(x=100), dict(output_width=79), dict(end=0.1)]:
                self.assertEqual(client.post("/api/video/cut", json=dict(spec, **bad)).status_code, 400)
            r = client.post("/api/video/cut", json=spec)
            self.assertEqual(r.status_code, 200, r.text)
            job_id = r.json()["jobs"][0]["id"]
            for _ in range(150):
                job = service._jobs[job_id]
                if job["status"] != "running":
                    break
                time.sleep(.1)
            self.assertEqual(job["status"], "done", job)
            result = Path(job["outputs"][0])
            meta = service._probe_media_meta(result)
            self.assertEqual(meta["dimensions"], "80x80")
            self.assertEqual(meta["frames"], 10)
            self.assertTrue(meta["has_audio"])
            settings = read_media_settings(str(result), "video")
            self.assertTrue(has_wangp_settings(settings))
            self.assertEqual(settings["resolution"], "80x80")
            self.assertEqual(settings["seed"], 42)
            self.assertEqual(service.image_settings(result.name, str(result.stat().st_mtime_ns))["recipe"]["start"], .5)
            options = client.post("/api/video/export-options", json=spec).json()["choices"]
            self.assertEqual(set(options), {"compatible","quality","small","silent","audio","gif"})
            for preset in options:
                req = dict(path=path.name, revision=spec["revision"], preset=preset)
                export = client.post("/api/video/export", json=req)
                jid = export.json()["jobs"][0]["id"]
                for _ in range(100):
                    done = service._jobs[jid]
                    if done["status"] != "running":
                        break
                    time.sleep(.1)
                self.assertEqual(done["status"], "done", done)
                copy = Path(done["outputs"][0])
                subprocess.run([service._ffmpeg_bin(), "-v", "error", "-xerror", "-i", str(copy),
                                "-f", "null", "-"], check=True)
                if preset not in ("audio", "gif"):
                    meta = service._probe_media_meta(copy)
                    self.assertEqual(meta["has_audio"], preset != "silent")
                    self.assertAlmostEqual(meta["duration_s"], 2, places=1)
                self.assertEqual(service.image_settings(copy.name, str(copy.stat().st_mtime_ns))["recipe"]["preset"], preset)
            self.assertEqual(before, client.get("/api/file", params=dict(path=path.name, download=True)).content)
            self.assertEqual(before, path.read_bytes())

    def test_verified_video_copy_and_details(self):
        from threading import Event
        from plugins.studio.video import render_copy, supports_encoder
        with TemporaryDirectory() as folder:
            service = StudioService(session_override=self.session, outputs_dir_override=folder)
            ffmpeg = service._ffmpeg_bin()
            self.assertTrue(supports_encoder(ffmpeg, "libx264"))
            self.assertFalse(supports_encoder(ffmpeg, "studio_invalid"))
            clip = Path(folder) / "sample.mp4"
            args = ["-f", "lavfi", "-i", "color=size=128x96:rate=24000/1001",
                    "-f", "lavfi", "-i", "sine=frequency=440", "-t", "0.5", "-c:v", "libx264", "-c:a", "aac"]
            stop = Event()
            result = render_copy(ffmpeg, args, clip, stop, expected_size=(128, 96), audio_tracks=1)
            client = TestClient(create_app(service))
            params = {"path": clip.name, "revision": result["revision"]}
            response = client.get("/api/video/details", params=params)
            self.assertEqual(response.json()["video"]["avg_frame_rate"], "24000/1001")
            self.assertEqual(response.json()["audio"][0]["codec_name"], "aac")
            self.assertEqual(client.get("/api/video/details", params=dict(params, revision="old")).status_code, 400)
            with self.assertRaises(ValueError):
                render_copy(ffmpeg, args, Path(folder) / "wrong.mp4", stop, expected_size=(1, 1))
            stop.set()
            with self.assertRaises(InterruptedError):
                render_copy(ffmpeg, args, Path(folder) / "cancel.mp4", stop)
            self.assertEqual(list(Path(folder).iterdir()), [clip])

    def test_soundtrack_validation(self):
        from shared.tinyvae.media import encode_video
        with TemporaryDirectory() as root, patch("plugins.studio.service._soundtrack_models", return_value=[
                dict(model_type="studio_prismaudio", name="PrismAudio", availability={"status": "missing"},
                     capabilities={"negative": False})]):
            service = StudioService(session_override=self.session, outputs_dir_override=root)
            client = TestClient(create_app(service))
            video = Path(root, "scene.mp4")
            video.write_bytes(encode_video([Image.new("RGB", (96, 64), "red")] * 12, 6, lambda: False).video)
            data = dict(model_type="studio_prismaudio", task_name="Create audio for video",
                        attachments={"video_source": video.name})
            self.assertEqual(client.post("/api/output-size", json=data).json()["duration_s"], 2)
            for changes, message in [({}, "download"), (dict(video_source_revision="1"), "changed"),
                                     (dict(soundtrack_download=True, soundtrack_mode="mix"), "Mix"),
                                     (dict(soundtrack_download=True, negative_prompt="buzz"), "negative"),
                                     (dict(attachments={}), "reference video")]:
                response = client.post("/api/generate", json=dict(data, **changes))
                self.assertEqual(response.status_code, 400)
                self.assertIn(message, response.json()["detail"])
            self.session.submit_audio_remux.assert_not_called()

    def test_video_gallery_metadata_media_meta_and_edit_source(self):
        from shared.tinyvae.media import encode_video

        clip = encode_video([Image.new("RGB", (128, 80), c) for c in ("red", "green", "blue")] * 6, 12, lambda: False)
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            client = TestClient(create_app(service))
            out = Path(directory) / "vid_out.mp4"
            out.write_bytes(clip.video)

            with patch.object(service, "_probe_media_meta", wraps=service._probe_media_meta) as probe:
                items = service.list_gallery()
                self.assertEqual(items[0]["dimensions"], "128x80")
                self.assertEqual(items[0]["fps"], 12.0)
                self.assertEqual(items[0]["frames"], 18)
                self.assertTrue(items[0]["codec"])
                self.assertIn("audio_codec", items[0])
                self.assertAlmostEqual(items[0]["duration_s"], 1.5, places=1)
                self.assertEqual(probe.call_count, 1)
                service.list_gallery()
                self.assertEqual(probe.call_count, 1)

            meta_res = client.get("/api/media-meta", params={"path": "vid_out.mp4"})
            self.assertEqual(meta_res.status_code, 200)
            self.assertEqual(meta_res.json()["dimensions"], "128x80")
            self.assertEqual(client.get("/api/media-meta", params={"path": "../secret.mp4"}).status_code, 403)
            self.assertEqual(client.get("/api/media-meta", params={"path": "missing.mp4"}).status_code, 404)

            md = self.session.get_model_def.return_value
            md.update(metadata={"main_output": ["video"], "media_inputs": {"video": {"control": True}}},
                      guide_custom_choices={"choices": [["Control", "VG"]]})
            with patch("plugins.studio.service.threading.Thread"):
                res = service.generate({
                    "model_type": "example", "task_name": "Edit a video",
                    "attachments": {"video_guide": "vid_out.mp4"},
                })
            self.assertEqual(res["jobs"][0]["edit_source"], "vid_out.mp4")

            from postprocessing import catalog as pp_catalog
            proc = {"id": "lanczos", "label": "Lanczos", "type": pp_catalog.PROCESS_TYPE_SPATIAL_UPSAMPLING, "parameters": []}
            with patch.object(pp_catalog, "find_processes", return_value=[proc]), \
                 patch.object(pp_catalog, "normalize_parameters", return_value=({}, None)), \
                 patch.object(pp_catalog, "build_process_value", return_value="L"), \
                 patch.object(pp_catalog, "task_parameters", return_value={}), \
                 patch("plugins.studio.service.threading.Thread"):
                pp = service.postprocess({"path": "vid_out.mp4", "revision": items[0]["revision"], "process_id": "lanczos"})
            self.assertEqual(pp["jobs"][0]["edit_source"], "vid_out.mp4")
            temporal = dict(proc, id="rife", type=pp_catalog.PROCESS_TYPE_TEMPORAL_UPSAMPLING)
            payload = dict(path=out.name, revision=items[0]["revision"], process_id="rife",
                           secondary={"process_id":"lanczos", "parameters":{}})
            with patch.object(pp_catalog, "find_processes", side_effect=lambda kind, key, **kw: [temporal if key == "rife" else proc]), patch.object(
                    pp_catalog, "build_process_value", side_effect=lambda p, params: p["id"]), patch(
                    "plugins.studio.service.threading.Thread") as thread:
                self.assertEqual(client.post("/api/postprocess", json=payload).status_code, 200)
                links = thread.call_args.kwargs["args"][2]
                self.assertEqual(links["postprocess"]["secondary"]["process_id"], "lanczos")
                payload["secondary"]["process_id"] = "rife"
                self.assertEqual(client.post("/api/postprocess", json=payload).status_code, 400)

    def test_lineage_gallery_pagination_postprocess_restore_and_batch_trash(self):
        import os

        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            client = TestClient(create_app(service))
            root = Path(directory)

            # Create 3 images so pagination/search and batch delete can be exercised.
            for idx, name in enumerate(("old_castle.png", "mid_forest.png", "src_cat.png")):
                p = root / name
                p.write_bytes(_png_bytes((32, 32)))
                p.with_suffix(".json").write_text(json.dumps({
                    "type": "WanGP", "model_type": "example", "prompt": f"prompt {name}", "seed": idx + 1,
                }), encoding="utf-8")
                os.utime(p, (1000 + idx * 10, 1000 + idx * 10))

            # Crop sets edit_source + .studio-sources lineage visible in list_gallery_page.
            src_rev = str((root / "src_cat.png").stat().st_mtime_ns)
            cropped = service.crop_image("src_cat.png", src_rev, 0, 0, 20, 20)
            self.assertEqual(cropped["edit_source"], "src_cat.png")
            self.assertEqual(cropped["lineage"]["source"], "src_cat.png")
            self.assertEqual(cropped["lineage"]["task"], "Crop & Resize")
            self.assertTrue(cropped["lineage"]["source_exists"])

            # Pagination + server-side search beyond limit=2 slice.
            page = client.get("/api/gallery", params={"limit": 2}).json()
            self.assertEqual(len(page["items"]), 2)
            self.assertEqual(page["total"], 4)
            self.assertTrue(page["has_more"])
            searched = client.get("/api/gallery", params={"limit": 1, "q": "castle"}).json()
            self.assertEqual([i["name"] for i in searched["items"]], ["old_castle.png"])
            self.assertEqual(searched["filtered_total"], 1)

            # Native/masked Outpaint image records edit_source for auto-compare.
            self.session.get_model_def.return_value = {
                "metadata": {"main_output": ["image"]},
                "image_outputs": True,
                "inpaint_support": True,
                "video_guide_outpainting": [1, 2],
                "guide_preprocessing": {"selection": ["", "PV", "MV"]},
            }
            self.session.get_default_settings.return_value = {"image_mode": 1, "video_guide_outpainting": "#"}
            with patch("plugins.studio.service.threading.Thread"):
                outpaint_job = service.generate({
                    "model_type": "flux2_dev",
                    "task_name": "Outpaint image",
                    "video_outpaint_mode": "ratio",
                    "video_outpaint_ratio": "16:9",
                    "attachments": {"image_guide": "src_cat.png"},
                })
            self.assertEqual(outpaint_job["jobs"][0]["edit_source"], "src_cat.png")

            # list_postprocesses surfaces catalog failures distinctly from empty catalogs.
            with patch("builtins.__import__", side_effect=RuntimeError("catalog boom")):
                failed = service.list_postprocesses()
            self.assertEqual(failed["image"], [])
            self.assertEqual(failed["video"], [])
            self.assertIn("catalog boom", failed["error"])

            # Postprocess lineage saves processor/params in .studio-sources & Recreate restores them.
            pp_out = root / "upscaled.png"
            pp_out.write_bytes(_png_bytes((64, 64)))
            service._save_sources(pp_out, {
                "task": "Post-process",
                "postprocess": {
                    "process_id": "lanczos",
                    "label": "Lanczos",
                    "kind": "image",
                    "source": "src_cat.png",
                    "parameters": {"multiplier": 2},
                },
            })
            restored_pp = service.image_settings(pp_out.name, str(pp_out.stat().st_mtime_ns))
            self.assertEqual(restored_pp["kind"], "postprocess")
            self.assertEqual(restored_pp["process_id"], "lanczos")
            self.assertEqual(restored_pp["parameters"], {"multiplier": 2})
            self.assertEqual(restored_pp["source"]["path"], "src_cat.png")

            # Batch delete moves all selected files into a single trash folder with one Undo.
            g_items = {i["name"]: i for i in service.list_gallery(limit=20)}
            del_res = client.post("/api/gallery/delete-batch", json={
                "items": [
                    {"path": "old_castle.png", "revision": g_items["old_castle.png"]["revision"]},
                    {"path": "mid_forest.png", "revision": g_items["mid_forest.png"]["revision"]},
                ]
            })
            self.assertEqual(del_res.status_code, 200)
            self.assertEqual(del_res.json()["count"], 2)
            self.assertFalse((root / "old_castle.png").exists())
            self.assertFalse((root / "mid_forest.png").exists())
            undo_res = client.post("/api/gallery/restore-trash", json={"trash_id": del_res.json()["trash_id"]})
            self.assertEqual(undo_res.status_code, 200)
            self.assertEqual(undo_res.json()["count"], 2)
            self.assertTrue((root / "old_castle.png").is_file())
            self.assertTrue((root / "mid_forest.png").is_file())

    def test_reference_metadata_persistence_and_verified_limit(self):
        from plugins.studio.service import _editor, _reference_limit_info

        # Control-route V editor reports verified limit = 1; unverified defaults report limit_verified=False.
        v_def = {
            "metadata": {"main_output": ["image"], "media_inputs": {"image": {"control": True}}},
            "image_prompt_types_allowed": "V",
            "guide_custom_choices": {"choices": [["Control", "V"]]},
        }
        v_ed = _editor(v_def, v_def["metadata"])
        self.assertEqual(v_ed["route"], "V")
        self.assertEqual(v_ed["limit"], 1)
        self.assertTrue(v_ed["limit_verified"])

        unverified_def = {
            "metadata": {"main_output": ["image"], "media_inputs": {"image": {"reference": True}}},
            "image_ref_choices": {"choices": [["Refs", "I"]]},
        }
        lim, verified = _reference_limit_info(unverified_def, unverified_def["metadata"]["media_inputs"]["image"], "custom_arch", "general", "I")
        self.assertEqual(lim, 16)
        self.assertFalse(verified)

        with TemporaryDirectory() as directory:
            self.session.get_model_def.return_value = {
                "metadata": {"main_output": ["image"], "media_inputs": {"image": {"reference": True}}},
                "image_ref_choices": {"choices": [["Main", "KI"]]},
                "max_image_refs": 4,
            }
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            root = Path(directory)
            (root / "a.png").write_bytes(_png_bytes())
            (root / "b.png").write_bytes(_png_bytes())
            out = root / "edited.png"
            out.write_bytes(_png_bytes())
            self.session.submit_task.return_value.result.return_value = SimpleNamespace(success=True, generated_files=[str(out)], errors=[])

            with patch("plugins.studio.service.threading.Thread"):
                res = service.generate({
                    "model_type": "example",
                    "task_name": "AI Edit",
                    "prompt": "Apply image 2 costume to image 1",
                    "prompt_raw": "Apply @Image2 costume to @Image1",
                    "attachments": {"image_refs": ["a.png", "b.png"]},
                    "image_ref_meta": [{"role": "", "uid": "u1"}, {"role": "character", "who": "hero", "uid": "u2"}],
                })
            # Persist sources cleanly and verify Recreate (image_settings) restores role/who/uid + unresolved prompt_raw.
            sources_payload = {
                "prompt_parts": {"authored":"Apply @Image2 costume", "preset":"to @Image1", "custom":True,
                                 "bindings":{"1":"u1","2":"u2"}},
                "effective_prompt": "Apply image 2 costume to image 1",
                "edit_task": "AI Edit",
                "image_refs": ["a.png", "b.png"],
                "image_ref_meta": [{"uid": "u1"}, {"role": "character", "label": "Hero", "who": "hero", "uid": "u2"}],
                "prompt_raw": "Apply @Image2 costume to @Image1",
            }
            service._save_sources(out, sources_payload)
            (root / "edited.json").write_text(json.dumps({
                "type": "WanGP", "model_type": "example", "prompt": res["jobs"][0]["prompt"],
                "video_prompt_type": "KI", "image_mode": 1,
            }), encoding="utf-8")
            with patch("plugins.studio.service.read_media_settings", return_value={
                "type": "WanGP", "model_type": "example", "prompt": "Apply image 2 costume to image 1",
                "video_prompt_type": "KI", "image_mode": 1,
            }):
                restored = service.image_settings(out.name, str(out.stat().st_mtime_ns))
            self.assertEqual(restored["prompt"], "Apply @Image2 costume to @Image1")
            self.assertEqual(restored["attachments"]["image_refs"][1]["role"], "character")
            self.assertEqual(restored["attachments"]["image_refs"][1]["who"], "hero")
            self.assertEqual(restored["attachments"]["image_refs"][1]["label"], "Hero")
            self.assertEqual(restored["prompt_parts"], sources_payload["prompt_parts"])
            self.assertEqual(restored["effective_prompt"], sources_payload["effective_prompt"])
            self.assertEqual(restored["attachments"]["image_refs"][1]["uid"], "u2")

            # Backwards compatibility: old plain-path sources without image_ref_meta still restore cleanly.
            service._save_sources(out, {"edit_task": "AI Edit", "image_refs": ["a.png", "b.png"]})
            with patch("plugins.studio.service.read_media_settings", return_value={
                "type": "WanGP", "model_type": "example", "prompt": "Legacy prompt",
                "video_prompt_type": "KI", "image_mode": 1,
            }):
                legacy = service.image_settings(out.name, str(out.stat().st_mtime_ns))
            self.assertEqual([r["name"] for r in legacy["attachments"]["image_refs"]], ["a.png", "b.png"])
            self.assertEqual(legacy["prompt"], "Legacy prompt")

    def test_invalid_mention_payloads(self):
        for payload in [dict(prompt="@Image1"), dict(prompt="@MissingImage2"),
                        dict(prompt="image 2", prompt_raw="@Image2"),
                        dict(prompt="image 2", prompt_raw="@Image1"),
                        dict(prompt="image 1", prompt_raw="@Image1", image_ref_meta=[{"uid":"a"}],
                             prompt_parts={"preset":"@Image1", "bindings":{"1":"b"}})]:
            with self.assertRaises(ValueError):
                StudioService._validate_mentions(payload, 1)

    def test_mentions_pass_through_all_reference_tasks(self):
        import wave
        from shared.tinyvae.media import encode_video

        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            root = Path(directory)
            (root / "start.png").write_bytes(_png_bytes())
            (root / "ref1.png").write_bytes(_png_bytes())
            (root / "ref2.png").write_bytes(_png_bytes())
            clip = encode_video([Image.new("RGB", (64, 64), "red"), Image.new("RGB", (64, 64), "blue")], 6, lambda: False)
            (root / "clip.mp4").write_bytes(clip.video)
            wav_buf = io.BytesIO()
            with wave.open(wav_buf, "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\x00\x00" * 4000)
            (root / "voice.wav").write_bytes(wav_buf.getvalue())

            img_def = {
                "metadata": {"main_output": ["image"], "media_inputs": {"image": {"reference": True}}},
                "guide_custom_choices_image": {"choices": [["Control", "VG"]]},
                "image_ref_choices": {"choices": [["Main", "KI"], ["References", "I"]]},
                "max_image_refs": 4,
            }
            vid_def = {
                "metadata": {"main_output": ["video"], "media_inputs": {"image": {"start": True, "reference": True}, "video": {"control": True, "mask": True}}},
                "guide_custom_choices": {"choices": [["Control", "VG"]]},
                "audio_prompt_type_sources": {"choices": [["Audio", "A"]]},
                "video_guide_outpainting": [0],
                "max_image_refs": 4,
            }
            cases = [
                ("Animate an image", "video", vid_def, {"image_start": "start.png"}),
                ("Image to image", "image", img_def, {"image_guide": "start.png"}),
                ("Edit a video", "video", vid_def, {"video_guide": "clip.mp4"}),
                ("Outpaint a video", "video", vid_def, {"video_guide": "clip.mp4"}, {"video_outpaint_mode": "ratio", "video_outpaint_ratio": "16:9"}),
                ("Audio-driven video", "video", vid_def, {"audio_guide": "voice.wav"}),
            ]
            for task_name, media_type, model_def, base_att, *extra in cases:
                self.session.get_model_def.return_value = model_def
                payload = {
                    "model_type": "example",
                    "media_type": media_type,
                    "task_name": task_name,
                    "prompt": "Use image 2 in scene",
                    "prompt_raw": "Use @Image2 in scene",
                    "attachments": {**base_att, "image_refs": ["ref1.png", "ref2.png"]},
                    "image_ref_meta": [{"uid": "u1"}, {"role": "prop", "uid": "u2"}],
                    **(extra[0] if extra else {}),
                }
                settings, _, _ = service._prepare_settings(self.session, payload)
                self.assertEqual(service.preview_prompt(payload)["prompt"], settings["prompt"])
                self.assertEqual([Path(p).name for p in settings["image_refs"]], ["ref1.png", "ref2.png"], task_name)
                with patch("plugins.studio.service.threading.Thread") as th:
                    out = root / f"{task_name.replace(' ', '_').lower()}.png"
                    out.write_bytes(_png_bytes())
                    self.session.submit_task.return_value.result.return_value = SimpleNamespace(
                        success=True, generated_files=[str(out)], errors=[],
                    )
                    service.generate(payload)
                    sources = th.call_args.kwargs["args"][2] if th.call_args.kwargs else th.call_args.args[2]
                    self.assertEqual(sources.get("prompt_raw"), "Use @Image2 in scene", task_name)
                    self.assertEqual(sources.get("image_refs"), ["ref1.png", "ref2.png"], task_name)

    def test_plugin_requests_song_draft_global(self):
        from plugins.studio.plugin import StudioPlugin

        plugin = StudioPlugin()
        with patch.object(plugin, "add_tab"), patch.object(plugin, "register_web_app"):
            plugin.setup_ui()
        self.assertIn("exec_prompt_enhancer_engine", plugin.global_requests)

    def test_video_cut_strips_embedded_metadata_and_handles_deleted_sources(self):
        import time
        from shared.utils.media_settings import has_wangp_settings, read_media_settings

        with TemporaryDirectory() as folder:
            service = StudioService(session_override=self.session, outputs_dir_override=folder)
            path = Path(folder) / "embedded.mp4"
            embedded = json.dumps({"type": "WanGP", "model_type": "example", "resolution": "128x96", "video_length": 20, "seed": 7})
            subprocess.run([
                service._ffmpeg_bin(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x96:rate=10",
                "-t", "2", "-c:v", "libx264", "-metadata", f"comment={embedded}", str(path),
            ], check=True)
            spec = dict(path=path.name, revision=str(path.stat().st_mtime_ns), x=0, y=0, width=64, height=64,
                        output_width=80, output_height=80, start=0.0, end=1.0)
            client = TestClient(create_app(service))
            res = client.post("/api/video/cut", json=spec)
            self.assertEqual(res.status_code, 200, res.text)
            job_id = res.json()["jobs"][0]["id"]
            for _ in range(150):
                job = service._jobs[job_id]
                if job["status"] != "running":
                    break
                time.sleep(0.05)
            self.assertEqual(job["status"], "done", job)
            cut_path = Path(job["outputs"][0])
            read_back = read_media_settings(str(cut_path), "video")
            self.assertTrue(has_wangp_settings(read_back))
            self.assertEqual(read_back["resolution"], "80x80")
            self.assertEqual(read_back["video_length"], 10)

            # Deleting the source video falls back to the trimmed video's own WanGP settings.
            path.unlink()
            restored = service.image_settings(cut_path.name, str(cut_path.stat().st_mtime_ns))
            self.assertEqual(restored["model_type"], "example")
            self.assertEqual(restored["resolution"], "80x80")

            # Cropped image without WanGP settings returns source_missing instead of 404 when source is deleted.
            src_img = Path(folder) / "orig.png"
            src_img.write_bytes(_png_bytes((32, 32)))
            cropped = service.crop_image(src_img.name, str(src_img.stat().st_mtime_ns), 0, 0, 16, 16)
            src_img.unlink()
            crop_restore = service.image_settings(cropped["name"], cropped["revision"])
            self.assertEqual(crop_restore["kind"], "crop_image")
            self.assertTrue(crop_restore["source_missing"])

            # Unknown model_type during _video_copy does not fail the FFmpeg export/cut.
            self.session.get_model_def.return_value = None
            src2 = Path(folder) / "retired.mp4"
            subprocess.run([
                service._ffmpeg_bin(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=64x64:rate=10",
                "-t", "1", "-c:v", "libx264", str(src2),
            ], check=True)
            src2.with_suffix(".json").write_text(json.dumps({"type": "WanGP", "model_type": "retired_model"}), encoding="utf-8")
            copied = service._video_copy(src2, dict(path=src2.name, revision=str(src2.stat().st_mtime_ns),
                                                 output_width=64, output_height=64),
                                         ["-protocol_whitelist", "file", "-i", str(src2), "-c:v", "libx264", "-an"],
                                         0, __import__("threading").Event(), "export")
            self.assertTrue(copied.is_file())

    def test_enhance_and_generate_cleanup_temp_masks(self):
        from io import BytesIO
        self.session.get_model_def.return_value = {
            "metadata": {"main_output": ["image"]}, "image_outputs": True, "inpaint_support": True,
        }
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            guide = service.upload_attachment("base.png", _png_bytes((32, 32)))
            mbuf = BytesIO()
            Image.new("RGBA", (32, 32), (255, 255, 255, 128)).save(mbuf, format="PNG")
            mask = service.upload_attachment("paint.png", mbuf.getvalue())

            host = Mock()
            host.server_config = {"enhancer_enabled": True}
            host.get_model_def.return_value = self.session.get_model_def.return_value
            host.get_prompt_enhancer_choices.return_value = ([("Default", "T")], "T", None)
            host.enhance_prompt.return_value = ("Enhanced prompt", "", "")
            self.session._state = {}
            self.session.get_default_settings.return_value.update(
                multi_images_gen_type=0, multi_prompts_gen_type=0,
                image_prompt_type="", audio_prompt_type="",
            )
            service.plugin = host

            before_uploads = sorted(p.name for p in service.uploads_dir().iterdir())
            out = service.enhance({
                "model_type": "example", "task_name": "Inpaint", "prompt": "cat",
                "attachments": {"image_guide": guide["path"], "image_mask": mask["path"]},
            })
            self.assertEqual(out["prompt"], "Enhanced prompt")
            self.assertEqual(sorted(p.name for p in service.uploads_dir().iterdir()), before_uploads)
            self.assertFalse(any(service._work_dir().iterdir()))

            # Failed generate() cleans up synthesized mask PNGs in .studio-work/.
            self.session.submit_task.side_effect = RuntimeError("queue down")
            with self.assertRaisesRegex(ValueError, "queue down"):
                service.generate({
                    "model_type": "example", "task_name": "Inpaint", "prompt": "cat",
                    "attachments": {"image_guide": guide["path"], "image_mask": mask["path"]},
                })
            self.assertFalse(any(service._work_dir().iterdir()))

            # Successful generate() cleans up synthesized mask PNGs once the watcher finishes.
            self.session.submit_task.side_effect = None
            out_img = Path(directory) / "done.png"
            out_img.write_bytes(_png_bytes((32, 32)))
            self.session.submit_task.return_value = SimpleNamespace(
                result=lambda: SimpleNamespace(success=True, generated_files=[str(out_img)], errors=[]),
                cancel=lambda: None,
            )
            res = service.generate({
                "model_type": "example", "task_name": "Inpaint", "prompt": "cat",
                "attachments": {"image_guide": guide["path"], "image_mask": mask["path"]},
            })
            jid = res["jobs"][0]["id"]
            import time
            for _ in range(50):
                if service._jobs[jid]["status"] == "done":
                    break
                time.sleep(0.05)
            self.assertEqual(service._jobs[jid]["status"], "done")
            self.assertFalse(any(service._work_dir().iterdir()))

    def test_inspect_video_pyav_fallback_and_uncached_render_copy(self):
        from threading import Event
        from plugins.studio import video as studio_video

        with TemporaryDirectory() as folder:
            service = StudioService(session_override=self.session, outputs_dir_override=folder)
            ffmpeg = service._ffmpeg_bin()
            clip = Path(folder) / "pyav.mp4"
            args = ["-f", "lavfi", "-i", "color=size=96x64:rate=12", "-t", "0.5", "-c:v", "libx264"]
            studio_video.inspect_video.cache_clear()
            with patch("plugins.studio.video.shutil.which", return_value=None), \
                 patch("shared.utils.video_decode.resolve_media_binary", return_value=None):
                info = studio_video.render_copy(ffmpeg, args, clip, Event(), expected_size=(96, 64))
                self.assertEqual(info["display_size"], [96, 64])
                self.assertEqual(studio_video.inspect_video.cache_info().currsize, 0)
                details = studio_video.inspect_video(clip, info["revision"], info["size"])
                self.assertEqual(details["display_size"], [96, 64])

    def test_stale_preset_flags_cleared_and_audio_driven_video_restored(self):
        self.session.get_model_def.return_value = {
            "metadata": {"main_output": ["video"], "media_inputs": {"image": {"start": True, "reference": True}}},
            "image_prompt_types_allowed": "SE",
            "image_ref_choices": {"choices": [["Ref", "I"]]},
            "audio_prompt_type_sources": {"choices": [["Audio", "A"]]},
        }
        self.session.get_default_settings.return_value = {"num_inference_steps": 12}
        self.session.get_model_settings.return_value = {
            "content": {"image_prompt_type": "S", "video_prompt_type": "V", "audio_prompt_type": "A", "guidance_scale": 3}
        }
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            t2v, _, _ = service._prepare_settings(self.session, {
                "model_type": "example", "task_name": "Text to video", "preset_id": "builtin:demo", "prompt": "clouds",
            })
            self.assertEqual(t2v["image_prompt_type"], "")
            self.assertEqual(t2v["video_prompt_type"], "")
            self.assertEqual(t2v["audio_prompt_type"], "")

            # Audio-driven video with optional image_start restores as Audio-driven video.
            import wave, time
            root = Path(directory)
            (root / "start.png").write_bytes(_png_bytes())
            wav_buf = io.BytesIO()
            with wave.open(wav_buf, "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\x00\x00" * 4000)
            (root / "voice.wav").write_bytes(wav_buf.getvalue())
            out_vid = root / "audio_driven.mp4"
            from shared.tinyvae.media import encode_video
            out_vid.write_bytes(encode_video([Image.new("RGB", (64, 64), "red")] * 6, 6, lambda: False).video)
            out_vid.with_suffix(".json").write_text(json.dumps({
                "type": "WanGP", "model_type": "example", "image_prompt_type": "S", "audio_prompt_type": "A",
            }), encoding="utf-8")
            self.session.submit_task.return_value = SimpleNamespace(
                result=lambda: SimpleNamespace(success=True, generated_files=[str(out_vid)], errors=[]),
                cancel=lambda: None,
            )
            res = service.generate({
                "model_type": "example", "task_name": "Audio-driven video",
                "attachments": {"audio_guide": "voice.wav", "image_start": "start.png"},
            })
            jid = res["jobs"][0]["id"]
            for _ in range(50):
                if service._jobs[jid]["status"] == "done":
                    break
                time.sleep(0.05)
            restored = service.image_settings(out_vid.name, str(out_vid.stat().st_mtime_ns))
            self.assertEqual(restored["task"], "Audio-driven video")

    def test_ws_binary_frames_seed_null_save_frame_and_publish_fallback(self):
        from plugins.studio.video import publish_file
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            endpoint = next(r.endpoint for r in create_app(service).routes if r.path == "/api/events")

            async def run_ws():
                msgs = [{"type": "websocket.receive", "bytes": b"\x00\x01"}, {"type": "websocket.disconnect", "code": 1000}]
                class BinarySocket:
                    async def accept(self): pass
                    async def receive(self): return msgs.pop(0)
                    async def send_text(self, text): pass
                    async def close(self, code=1000): pass
                await asyncio.wait_for(endpoint(BinarySocket()), timeout=2)

            asyncio.run(run_ws())

            client = TestClient(create_app(service))
            with patch("plugins.studio.service.threading.Thread"):
                r = client.post("/api/generate", json={
                    "model_type": "example", "seed": None, "batch_size": None,
                })
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual(r.json()["jobs"][0]["seed"], -1)
                r2 = client.post("/api/generate", json={
                    "model_type": "example", "seed": 2**32 - 1, "batch_size": 2,
                })
                self.assertEqual([j["seed"] for j in r2.json()["jobs"]], [2**32 - 1, 0])

            # publish_file falls back cleanly when hardlink_to raises OSError.
            src = Path(directory) / "src.bin"
            dst = Path(directory) / "dst.bin"
            src.write_bytes(b"hello")
            with patch.object(Path, "hardlink_to", side_effect=OSError("unsupported")):
                publish_file(src, dst)
            self.assertEqual(dst.read_bytes(), b"hello")

            # preview_prompt degrades gracefully without attachments for Layer Decomposition.
            self.session.get_model_def.return_value = {
                "metadata": {"main_output": ["image"]}, "image_outputs": True,
                "specialities": ["layer decomposition"], "guide_custom_choices_image": {"choices": [["Layer", "V"]]},
            }
            self.assertEqual(service.preview_prompt({
                "model_type": "example", "task_name": "Layer Decomposition", "prompt": "",
            })["prompt"], "Decompose this image into 4 layers.")

            # save_frame publishes a gallery WS event.
            events = []
            unsub = service.subscribe(events.append)
            try:
                from shared.tinyvae.media import encode_video
                vid = Path(directory) / "clip.mp4"
                vid.write_bytes(encode_video([Image.new("RGB", (32, 32), "red")] * 6, 6, lambda: False).video)
                service.save_frame(vid.name, str(vid.stat().st_mtime_ns), 0.0)
            finally:
                unsub()
            self.assertTrue(any(e["type"] == "gallery" for e in events))

    def test_upstream_wearact_vidu_s3_and_fsrcnn_compatibility(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            root = Path(directory)
            (root / "garment.png").write_bytes(_png_bytes())
            (root / "ref2.png").write_bytes(_png_bytes())
            (root / "ref3.png").write_bytes(_png_bytes())
            from shared.tinyvae.media import encode_video
            vid = root / "clip.mp4"
            vid.write_bytes(encode_video([Image.new("RGB", (32, 32), "red")] * 6, 6, lambda: False).video)

            wearact_meta = {
                "model_type": "wearact_demo", "name": "WearAct 480p",
                "main_output": ["video"], "availability": {"status": "available"},
                "media_inputs": {"video": {"control": True}, "image": {"reference": True}},
            }
            wearact_def = {
                "metadata": wearact_meta, "architecture": "wearact",
                "lock_inference_steps": True, "no_lora": True, "one_image_ref_needed": True,
                "guide_custom_choices": {
                    "choices": [("Virtual Try-On", "UV")], "default": "UV", "visible": False,
                },
                "image_ref_choices": {
                    "choices": [("Match Garment Photo Aspect Ratio", "KI"), ("Use Selected Resolution", "I")],
                    "default": "I",
                },
            }
            vidu_meta = {
                "model_type": "vidu_edit_demo", "name": "Vidu S3 Editing Mini",
                "main_output": ["video"], "availability": {"status": "available"},
                "media_inputs": {"video": {"control": True}, "image": {"reference": True}},
            }
            vidu_def = {
                "metadata": vidu_meta, "architecture": "vidu_s3_editing_mini",
                "lock_inference_steps": True, "no_lora": True,
                "guide_custom_choices": {
                    "choices": [("Edit the Control Video", "UV"), ("Edit the Control Video with Reference Images", "UVI")],
                    "default": "UV",
                },
            }
            self.session.list_model_metadata.return_value = [wearact_meta, vidu_meta]
            self.session.get_model_def.side_effect = lambda mt: {"wearact_demo": wearact_def, "vidu_edit_demo": vidu_def}.get(mt)

            catalog = {m["model_type"]: m for m in service.list_catalog()["models"]}
            self.assertEqual(catalog["wearact_demo"]["video_edit_modes"], [{"label": "Virtual Try-On", "value": "UVI"}])
            self.assertEqual(catalog["wearact_demo"]["reference_limit"], 1)
            self.assertTrue(catalog["wearact_demo"]["capabilities"]["single_reference"])
            self.assertTrue(catalog["wearact_demo"]["capabilities"]["ref_needed"])
            self.assertEqual(catalog["vidu_edit_demo"]["reference_limit"], 2)

            # WearAct: 1 ref submits UVI even if client sends UV; 0 refs or 2 refs fail clearly.
            settings, _, _ = service._prepare_settings(self.session, {
                "model_type": "wearact_demo", "task_name": "Edit a video",
                "video_edit_mode": "UV",
                "attachments": {"video_guide": vid.name, "image_refs": ["garment.png"]},
            })
            self.assertEqual(settings["video_prompt_type"], "UVI")
            with self.assertRaisesRegex(ValueError, "requires a reference image"):
                service._prepare_settings(self.session, {
                    "model_type": "wearact_demo", "task_name": "Edit a video",
                    "attachments": {"video_guide": vid.name},
                })
            with self.assertRaisesRegex(ValueError, "at most 1 file"):
                service._prepare_settings(self.session, {
                    "model_type": "wearact_demo", "task_name": "Edit a video",
                    "attachments": {"video_guide": vid.name, "image_refs": ["garment.png", "ref2.png"]},
                })

            # Vidu S3 Edit: 0 refs -> UV (even if UVI sent); 1-2 refs -> UVI (even if UV sent); >2 fails.
            s_no_refs, _, _ = service._prepare_settings(self.session, {
                "model_type": "vidu_edit_demo", "task_name": "Edit a video",
                "video_edit_mode": "UVI",
                "attachments": {"video_guide": vid.name},
            })
            self.assertEqual(s_no_refs["video_prompt_type"], "UV")
            s_with_refs, _, _ = service._prepare_settings(self.session, {
                "model_type": "vidu_edit_demo", "task_name": "Edit a video",
                "video_edit_mode": "UV",
                "attachments": {"video_guide": vid.name, "image_refs": ["garment.png", "ref2.png"]},
            })
            self.assertEqual(s_with_refs["video_prompt_type"], "UVI")
            with self.assertRaisesRegex(ValueError, "at most 2 files"):
                service._prepare_settings(self.session, {
                    "model_type": "vidu_edit_demo", "task_name": "Edit a video",
                    "attachments": {"video_guide": vid.name, "image_refs": ["garment.png", "ref2.png", "ref3.png"]},
                })

            # FSRCNN catalog compatibility: extra 'realtime' key + float/int multiplier enum + checkpoint inventory.
            from postprocessing import catalog as pp_catalog
            from postprocessing import spatial_upsamplers
            fsrcnn_proc = {
                "id": "fsrcnn", "label": "FSRCNN", "description": "Lightweight neural upscaler.",
                "type": pp_catalog.PROCESS_TYPE_SPATIAL_UPSAMPLING, "media": ["image", "video"],
                "realtime": True, "status": "enabled",
                "parameters": [{"name": "multiplier", "type": "number", "enum": [1.5, 2.0], "required": True}],
            }
            fake_handler = SimpleNamespace(query_checkpoint_inventory=lambda: [{
                "name": "FSRCNN", "variant": "×2 FP16",
                "download_defs": [{"repoId": "DeepBeepMeep/Wan2.1", "sourceFolderList": ["FSRCNN"],
                                   "fileList": [["FSRCNN_x2_fp16.safetensors"]]}],
            }])
            with patch.object(pp_catalog, "query_processes", return_value=[fsrcnn_proc]), \
                 patch.object(pp_catalog, "find_processes", return_value=[fsrcnn_proc]), \
                 patch.object(spatial_upsamplers, "build_upsampling_value", side_effect=lambda pid, mult: f"{pid}*{mult:g}"), \
                 patch.object(spatial_upsamplers, "upsampler_handlers", return_value=[fake_handler]):
                listed = service.list_postprocesses()
                self.assertIsNone(listed["error"])
                entry = next(p for p in listed["image"] if p["id"] == "fsrcnn")
                self.assertTrue(entry["download_needed"])
                _, norm_half, val_half, _, _ = service._processor_settings(root / "garment.png", "image", {
                    "process_id": "fsrcnn", "parameters": {"multiplier": "1.5"},
                })
                self.assertEqual(norm_half["multiplier"], 1.5)
                self.assertEqual(val_half, "fsrcnn*1.5")
                _, norm_two, val_two, _, _ = service._processor_settings(root / "garment.png", "image", {
                    "process_id": "fsrcnn", "parameters": {"multiplier": "2"},
                })
                self.assertEqual(norm_two["multiplier"], 2.0)
                self.assertEqual(val_two, "fsrcnn*2")

    def test_3d_gallery_pairing_trash_and_view_endpoint(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            glb = root / "robot.glb"
            glb.write_bytes(b"glTF\x02\x00\x00\x00")
            png = root / "robot.png"
            png.write_bytes(_png_bytes())
            cams = root / "robot_cameras.json"
            cams.write_text("[]", encoding="utf-8")
            standalone = root / "solo.png"
            standalone.write_bytes(_png_bytes())

            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            fake_summary = {"kind": "mesh", "faces": 1200, "vertices": 650, "textured": True, "frame_count": 1}
            with patch("shared.utils.mesh_outputs.asset_summary", return_value=fake_summary):
                page = service.list_gallery_page(limit=20)
                names = [item["name"] for item in page["items"]]
                self.assertIn("robot.glb", names)
                self.assertIn("solo.png", names)
                self.assertNotIn("robot.png", names)
                self.assertEqual(page["total"], 2)
                robot = next(item for item in page["items"] if item["name"] == "robot.glb")
                self.assertEqual(robot["preview_path"], "robot.png")
                self.assertTrue(robot["has_cameras"])
                self.assertEqual(robot["mesh_summary"], fake_summary)

            # Deleting robot.glb moves .glb, .png, and _cameras.json together; restore_trash restores all three.
            deleted = service.delete_image("robot.glb", robot["revision"])
            self.assertFalse(glb.exists())
            self.assertFalse(png.exists())
            self.assertFalse(cams.exists())
            service.restore_trash(deleted["trash_id"])
            self.assertTrue(glb.is_file())
            self.assertTrue(png.is_file())
            self.assertTrue(cams.is_file())

            # /api/3d/view validates inputs and returns PNG bytes via render_asset_views.
            client = TestClient(create_app(service))
            rev = str(glb.stat().st_mtime_ns)
            with patch("shared.utils.mesh_outputs.render_asset_views", return_value=[Image.new("RGBA", (64, 64), (10, 20, 30, 255))]) as render_mock:
                res = client.get("/api/3d/view", params={"path": "robot.glb", "revision": rev, "angle": "front", "resolution": 256})
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.headers["content-type"], "image/png")
                self.assertTrue(res.content.startswith(b"\x89PNG"))
                self.assertEqual(render_mock.call_count, 1)
                # Second request hits cache.
                res2 = client.get("/api/3d/view", params={"path": "robot.glb", "revision": rev, "angle": "front", "resolution": 256})
                self.assertEqual(res2.status_code, 200)
                self.assertEqual(render_mock.call_count, 1)

            bad = client.get("/api/3d/view", params={"path": "robot.glb", "revision": rev, "angle": "diagonal"})
            self.assertEqual(bad.status_code, 400)

    def test_queue_persistence_cancel_all_and_temp_sweep(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            stale_verify = root / ".studio-verify-abc123"
            stale_tile = root / ("studioTile_" + "a" * 32)
            trash = root / ".studio-trash"
            sources = root / ".studio-sources"
            uploads = root / "studio_uploads"
            for folder in (stale_verify, stale_tile, trash, sources, uploads):
                folder.mkdir()

            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            removed = service._sweep_stale_temp_dirs(max_age_s=0)
            self.assertEqual(removed, 2)
            self.assertFalse(stale_verify.exists())
            self.assertFalse(stale_tile.exists())
            self.assertTrue(trash.is_dir())
            self.assertTrue(sources.is_dir())
            self.assertTrue(uploads.is_dir())

            # Cancel-all cancels every queued/running job via POST /api/jobs/cancel-all.
            handles = []
            def fake_submit(*args, **kwargs):
                h = SimpleNamespace(result=lambda: SimpleNamespace(success=False, generated_files=[], errors=[]), cancel=Mock())
                handles.append(h)
                return h
            self.session.submit_task.side_effect = fake_submit
            client = TestClient(create_app(service))
            with patch("plugins.studio.service.threading.Thread"):
                res = service.generate({"model_type": "example", "batch_size": 2, "seed": 1})
                self.assertEqual(len(res["jobs"]), 2)
            cancelled = client.post("/api/jobs/cancel-all")
            self.assertEqual(cancelled.status_code, 200)
            self.assertEqual(cancelled.json()["count"], 2)
            for h in handles:
                h.cancel.assert_called_once()

            # Restarting StudioService reloads terminal jobs and marks interrupted running jobs as error.
            (root / ".studio-jobs.json").write_text(json.dumps([
                {"id": "done1", "model_type": "example", "status": "done", "created_at": 10.0, "outputs": ["a.png"]},
                {"id": "run1", "model_type": "example", "status": "running", "created_at": 20.0, "outputs": []},
            ]), encoding="utf-8")
            restarted = StudioService(session_override=self.session, outputs_dir_override=directory)
            by_id = {j["id"]: j for j in restarted.list_jobs()}
            self.assertEqual(by_id["done1"]["status"], "done")
            self.assertEqual(by_id["run1"]["status"], "error")
            self.assertEqual(by_id["run1"]["error"], "Interrupted by server restart.")

    def test_dynamic_soundtrack_and_audio_voice_postprocessors(self):
        import wave
        from postprocessing import audio_processors
        from postprocessing import catalog as pp_catalog
        from plugins.studio.service import _soundtrack_methods, _soundtrack_models

        mock_handler = SimpleNamespace(
            enabled=lambda: True,
            query_audio_processor_def=lambda: {
                "name": "MockSound", "description": "Dynamic soundtrack",
                "methods": [("MockSound", "mock_sound")],
            },
            query_download_defs=lambda: [],
        )
        with patch.object(audio_processors, "processor_handlers", return_value=[mock_handler]), \
             patch.object(audio_processors, "handler_method_available", return_value=True), \
             patch.object(audio_processors, "method_metadata", return_value={"types": ("soundtrack",), "needs_audio_source": False, "needs_negative_prompt": True}), \
             patch.object(audio_processors, "find_processor", return_value=mock_handler):
            methods = _soundtrack_methods()
            self.assertEqual(methods["studio_mock_sound"], "mock_sound")
            models = list(_soundtrack_models())
            self.assertTrue(any(m["model_type"] == "studio_mock_sound" and m["availability"]["status"] == "available" for m in models))

        with TemporaryDirectory() as directory:
            root = Path(directory)
            wav = root / "voice.wav"
            with wave.open(str(wav), "wb") as w:
                w.setparams((1, 2, 8000, 0, "NONE", "NONE"))
                w.writeframes(b"\x00\x00" * 4000)
            from shared.tinyvae.media import encode_video
            vid = root / "clip.mp4"
            vid.write_bytes(encode_video([Image.new("RGB", (32, 32), "red")] * 6, 6, lambda: False).video)

            audio_edit_proc = {
                "id": "remove_vocals", "label": "Remove Vocals", "description": "Strip vocals",
                "type": pp_catalog.PROCESS_TYPE_AUDIO_EDIT, "media": ["audio"], "status": "enabled", "parameters": [],
            }
            voice_proc = {
                "id": "seedvc_one_speaker", "label": "Replace Voice", "description": "Swap speaker",
                "type": pp_catalog.PROCESS_TYPE_VOICE_REPLACEMENT, "media": ["video"], "status": "enabled",
                "parameters": [{"name": "voice_sample_media_id", "type": "string", "required": True}],
            }
            custom_sound_proc = {
                "id": "custom", "label": "Custom Audio Track", "description": "Replace with audio file",
                "type": pp_catalog.PROCESS_TYPE_SOUNDTRACK, "media": ["video"], "status": "enabled",
                "parameters": [{"name": "audio_media_id", "type": "string", "required": True}],
            }
            ai_sound_proc = {
                "id": "mmaudio", "label": "MMAudio", "description": "AI soundtrack",
                "type": pp_catalog.PROCESS_TYPE_SOUNDTRACK, "media": ["video"], "status": "enabled",
                "parameters": [{"name": "prompt", "type": "string", "required": False}],
            }

            def fake_query(kind, enabled_only=True):
                return {"image": [], "video": [voice_proc, custom_sound_proc, ai_sound_proc], "audio": [audio_edit_proc]}.get(kind, [])

            def fake_find(kind, pid, enabled_only=True):
                return [p for p in fake_query(kind, enabled_only) if p["id"] == pid]

            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            self.session.submit_audio_postprocessing.return_value = SimpleNamespace(
                result=lambda: SimpleNamespace(success=True, generated_files=[str(wav)], errors=[]),
                cancel=lambda: None,
            )
            self.session.submit_audio_remux.return_value = SimpleNamespace(
                result=lambda: SimpleNamespace(success=True, generated_files=[str(vid)], errors=[]),
                cancel=lambda: None,
            )
            with patch.object(pp_catalog, "query_processes", side_effect=fake_query), \
                 patch.object(pp_catalog, "find_processes", side_effect=fake_find):
                listed = service.list_postprocesses()
                self.assertEqual([p["id"] for p in listed["audio"]], ["remove_vocals"])
                self.assertEqual([p["id"] for p in listed["video"]], ["seedvc_one_speaker", "custom"])

                with patch("plugins.studio.service.threading.Thread"):
                    service.postprocess({"path": wav.name, "revision": str(wav.stat().st_mtime_ns), "process_id": "remove_vocals"})
                    self.session.submit_audio_postprocessing.assert_called_once()
                    self.assertEqual(self.session.submit_audio_postprocessing.call_args.kwargs["postprocess_audio"], "remove_vocals")

                    service.postprocess({
                        "path": vid.name, "revision": str(vid.stat().st_mtime_ns),
                        "process_id": "seedvc_one_speaker",
                        "parameters": {"voice_sample_media_id": wav.name},
                    })
                    self.session.submit_audio_remux.assert_called_once()
                    remux_kw = self.session.submit_audio_remux.call_args.kwargs
                    self.assertEqual(remux_kw["postprocess_audio"], "seedvc_one_speaker")
                    self.assertEqual(remux_kw["replace_voice_sample"], str(wav.resolve()))

    def test_pipeline_phase4_rerun_reason_save_intermediate_and_draft_conflict(self):
        from plugins.studio.pipelines import ConflictError, explain_step_rerun, step_sig_parts

        base_payload = {"model_type": "m1", "prompt": "a cat", "seed": 42, "aspect": "16:9"}
        p1 = step_sig_parts("t2i", base_payload, {"steps": 20}, [("w.bin", 1, 1)], ["aaa"], {"availability": {"status": "available"}})
        p_prompt = step_sig_parts("t2i", dict(base_payload, prompt="a dog"), {"steps": 20}, [("w.bin", 1, 1)], ["aaa"], {"availability": {"status": "available"}})
        p_seed = step_sig_parts("t2i", dict(base_payload, seed=99), {"steps": 20}, [("w.bin", 1, 1)], ["aaa"], {"availability": {"status": "available"}})
        p_file = step_sig_parts("t2i", base_payload, {"steps": 20}, [("w.bin", 1, 1)], ["bbb"], {"availability": {"status": "available"}})

        self.assertEqual(explain_step_rerun({}, p1)[0], "No previous result")
        self.assertEqual(explain_step_rerun({"sig_parts": p1}, p1, force=True)[0], "Forced regenerate")
        self.assertEqual(explain_step_rerun({"sig_parts": p1}, p1, retry=True)[0], "Retried after failure")
        self.assertEqual(explain_step_rerun({"sig_parts": p1}, p1, file_valid=False)[0], "Previous result file missing or changed")
        self.assertIn("prompt", explain_step_rerun({"sig_parts": p1}, p_prompt)[0])
        self.assertIn("seed", explain_step_rerun({"sig_parts": p1}, p_seed)[0])
        self.assertIn("input media", explain_step_rerun({"sig_parts": p1}, p_file)[0])
        self.assertEqual(explain_step_rerun({}, p1, file_valid=True)[1], [])

        with TemporaryDirectory() as directory:
            root = Path(directory)
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            graph = {
                "id": "pipe_phase4",
                "name": "Phase 4 Test",
                "description": "",
                "nodes": [
                    {"id": "n1", "type": "input.text", "label": "Prompt", "x": 0, "y": 0, "local": {"value": "hi"}, "links": {}, "required": True},
                ],
            }
            rec1 = service.pipelines.command({"action": "save", "graph": graph})
            self.assertTrue(rec1.get("draft_rev"))
            self.assertTrue(rec1.get("updated_at"))

            # Favorite toggle preserves draft content
            fav = service.pipelines.command({"action": "favorite", "id": "pipe_phase4"})
            self.assertTrue(fav["favorite"])
            self.assertEqual(fav["draft"]["name"], "Phase 4 Test")

            # Stale expected_draft_rev raises ConflictError without overwriting
            rec2 = service.pipelines.command({
                "action": "save",
                "graph": dict(graph, name="Updated"),
                "expected_draft_rev": rec1["draft_rev"],
            })
            self.assertNotEqual(rec2["draft_rev"], rec1["draft_rev"])
            with self.assertRaises(ConflictError) as ctx:
                service.pipelines.command({
                    "action": "save",
                    "graph": dict(graph, name="Stale Overwrite"),
                    "expected_draft_rev": rec1["draft_rev"],
                })
            self.assertEqual(ctx.exception.payload["server_draft"]["name"], "Updated")
            self.assertEqual(service.pipelines.library()[0]["draft"]["name"], "Updated")

            # save_intermediate verifies job ownership, step state, and path safely
            step_file = root / "studioPipe_0123456789abcdef0123456789abcdef.png"
            step_file.write_bytes(_png_bytes())
            sidecar = step_file.with_suffix(".json")
            sidecar.write_text('{"prompt":"hi"}', encoding="utf-8")
            job_id = "a" * 32
            published_events = []
            with service._lock:
                service._jobs[job_id] = {
                    "id": job_id,
                    "pipeline_id": "pipe_phase4",
                    "model_name": "Phase 4 Test",
                    "pipeline_labels": {"step1": "Generate Still"},
                    "pipeline_steps": {"step1": {"state": "Completed", "path": step_file.name}},
                }
            service.subscribe(published_events.append)

            # Reject arbitrary/invalid job and missing step
            with self.assertRaises(ValueError):
                service.pipelines.command({"action": "save_intermediate", "job_id": "not-hex", "step_id": "step1"})
            with self.assertRaises(ValueError):
                service.pipelines.command({"action": "save_intermediate", "job_id": job_id, "step_id": "missing"})

            saved = service.pipelines.command({"action": "save_intermediate", "job_id": job_id, "step_id": "step1"})
            dest = root / saved["path"]
            self.assertTrue(dest.is_file())
            self.assertTrue(saved["path"].startswith("PipelineStep_"))
            self.assertTrue(dest.with_suffix(".json").is_file())
            self.assertTrue(any(e.get("type") == "gallery" and e.get("image") == saved["path"] for e in published_events))
            sources = service._read_sources(dest)
            self.assertEqual(sources["pipeline_intermediate"]["step_id"], "step1")
            self.assertEqual(sources["pipeline_intermediate"]["job_id"], job_id)

    def test_pipeline_publish_conflicts_and_save_intermediate_action_override(self):
        from plugins.studio.pipelines import ConflictError, write_json

        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            client = TestClient(create_app(service))
            base = {
                "id": "pipe_pub_conf",
                "name": "Initial",
                "description": "",
                "nodes": [
                    {"id": "p", "type": "input.text", "label": "Prompt", "x": 0, "y": 0, "local": {"value": "hi"}, "links": {}, "required": True},
                    {"id": "t", "type": "t2i", "label": "Image", "x": 260, "y": 0, "local": {"model_type": "m1", "prompt": "", "seed": -1, "quality": "balanced"}, "links": {"prompt": "p"}, "required": False},
                    {"id": "o", "type": "out.image", "label": "Out", "x": 520, "y": 0, "local": {}, "links": {"media": "t"}, "required": False},
                ],
            }

            # 1. save-intermediate must not allow overriding action via body
            rec = service.pipelines.command({"action": "save", "graph": base})
            resp = client.post(
                "/api/pipelines/save-intermediate",
                json={"action": "delete", "id": "pipe_pub_conf", "job_id": "bad", "step_id": "s1"},
            )
            self.assertEqual(resp.status_code, 400)
            self.assertTrue((service.pipelines.folder / "pipe_pub_conf.json").is_file())

            # 2. Publish with stale expected_draft_rev must return 409 and not overwrite
            rec2 = service.pipelines.command({
                "action": "save",
                "graph": dict(base, name="Newer Draft"),
                "expected_draft_rev": rec["draft_rev"],
                "expected_exists": True,
            })
            pub_stale = client.post(
                "/api/pipelines",
                json={
                    "action": "publish",
                    "graph": dict(base, name="Stale Publish"),
                    "expected_draft_rev": rec["draft_rev"],
                    "expected_exists": True,
                },
            )
            self.assertEqual(pub_stale.status_code, 409)
            self.assertTrue(pub_stale.json().get("conflict"))
            self.assertEqual(service.pipelines.library()[0]["draft"]["name"], "Newer Draft")

            # 3. Deleted draft conflict on save & publish
            service.pipelines.command({
                "action": "delete",
                "id": "pipe_pub_conf",
                "expected_draft_rev": rec2["draft_rev"],
                "expected_revision": None,
            })
            with self.assertRaises(ConflictError) as del_ctx:
                service.pipelines.command({
                    "action": "publish",
                    "graph": base,
                    "expected_draft_rev": rec2["draft_rev"],
                    "expected_exists": True,
                })
            self.assertTrue(del_ctx.exception.payload.get("deleted"))

            # 4. Legacy unversioned record (no draft_rev)
            legacy_path = service.pipelines.folder / "pipe_legacy.json"
            legacy_graph = dict(base, id="pipe_legacy", name="Legacy")
            write_json(legacy_path, {"id": "pipe_legacy", "draft": legacy_graph, "enabled": False})
            # Brand-new client colliding with legacy record must conflict
            with self.assertRaises(ConflictError):
                service.pipelines.command({
                    "action": "save",
                    "graph": dict(legacy_graph, name="Collision"),
                    "expected_draft_rev": None,
                    "expected_exists": False,
                })
            # Client that opened legacy record can save it when still unversioned
            upgraded = service.pipelines.command({
                "action": "save",
                "graph": dict(legacy_graph, name="Upgraded"),
                "expected_draft_rev": None,
                "expected_exists": True,
            })
            self.assertTrue(upgraded.get("draft_rev"))
            # Another stale tab that still thinks it's unversioned now conflicts on publish
            with self.assertRaises(ConflictError):
                service.pipelines.command({
                    "action": "publish",
                    "graph": dict(legacy_graph, name="Legacy Tab Publish"),
                    "expected_draft_rev": None,
                    "expected_exists": True,
                })

    def test_pipeline_draft_management_discard_and_dependent_delete(self):
        from plugins.studio.pipelines import ConflictError

        with TemporaryDirectory() as directory:
            root = Path(directory)
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            service.list_catalog = lambda: {
                "models": [{
                    "model_type": "m1",
                    "media_type": "image",
                    "capabilities": {"text": True},
                    "availability": {"status": "available"},
                }],
            }
            client = TestClient(create_app(service))
            media = root / "keep_me.png"
            media.write_bytes(_png_bytes())

            child_graph = {
                "id": "pipe_child",
                "name": "Child Flow",
                "description": "",
                "nodes": [
                    {"id": "p", "type": "input.text", "label": "Prompt", "x": 0, "y": 0, "local": {"value": "v1"}, "links": {}, "required": True},
                    {"id": "t", "type": "t2i", "label": "Image", "x": 260, "y": 0, "local": {"model_type": "m1", "prompt": "", "seed": -1, "quality": "balanced"}, "links": {"prompt": "p"}, "required": False},
                    {"id": "o", "type": "out.image", "label": "Out", "x": 520, "y": 0, "local": {}, "links": {"media": "t"}, "required": False},
                ],
            }
            draft_only = dict(child_graph, id="pipe_draft_only", name="Unpublished Draft")
            service.pipelines.command({"action": "save", "graph": draft_only})

            # discard_draft rejects unpublished drafts.
            with self.assertRaises(ValueError):
                service.pipelines.command({"action": "discard_draft", "id": "pipe_draft_only"})

            # Publish child, mark favorite, then edit draft.
            pub = service.pipelines.command({"action": "publish", "graph": child_graph})
            service.pipelines.command({"action": "favorite", "id": "pipe_child", "favorite": True})
            edited = service.pipelines.command({
                "action": "save",
                "graph": dict(child_graph, name="Child Flow Draft Edit"),
                "expected_draft_rev": pub["draft_rev"],
                "expected_exists": True,
            })
            self.assertEqual(edited["draft"]["name"], "Child Flow Draft Edit")
            self.assertEqual(edited["published"]["name"], "Child Flow")

            # Stale expected_draft_rev on discard_draft raises ConflictError.
            with self.assertRaises(ConflictError):
                service.pipelines.command({
                    "action": "discard_draft",
                    "id": "pipe_child",
                    "expected_draft_rev": pub["draft_rev"],
                })

            # Active run blocks both discard_draft and delete.
            service.pipelines.running.add("pipe_child")
            try:
                with self.assertRaises(ValueError):
                    service.pipelines.command({"action": "discard_draft", "id": "pipe_child"})
                with self.assertRaises(ValueError):
                    service.pipelines.command({"action": "delete", "id": "pipe_child"})
            finally:
                service.pipelines.running.discard("pipe_child")

            # Valid discard_draft restores published revision while preserving ID, revision, enabled & favorite.
            restored = service.pipelines.command({
                "action": "discard_draft",
                "id": "pipe_child",
                "expected_draft_rev": edited["draft_rev"],
            })
            self.assertEqual(restored["draft"]["name"], "Child Flow")
            self.assertEqual(restored["id"], "pipe_child")
            self.assertEqual(restored["revision"], pub["revision"])
            self.assertTrue(restored["enabled"])
            self.assertTrue(restored["favorite"])
            self.assertNotEqual(restored["draft_rev"], edited["draft_rev"])

            # Create a parent referencing pipe_child -> delete must return 409 without confirm_dependents.
            parent_graph = {
                "id": "pipe_parent",
                "name": "Parent Flow",
                "description": "",
                "nodes": [
                    {"id": "p", "type": "input.text", "label": "Prompt", "x": 0, "y": 0, "local": {"value": "hi"}, "links": {}, "required": True},
                    {"id": "sub", "type": "pipeline", "label": "Child", "x": 260, "y": 0, "local": {"pipeline_id": "pipe_child", "child_revision": pub["revision"]}, "links": {"in_p": "p"}, "required": False},
                    {"id": "o", "type": "out.image", "label": "Out", "x": 520, "y": 0, "local": {}, "links": {"media": "sub"}, "required": False},
                ],
            }
            service.pipelines.command({"action": "save", "graph": parent_graph})
            blocked = client.post(
                "/api/pipelines",
                json={
                    "action": "delete",
                    "id": "pipe_child",
                    "expected_draft_rev": restored["draft_rev"],
                    "expected_revision": restored["revision"],
                },
            )
            self.assertEqual(blocked.status_code, 409)
            self.assertTrue(blocked.json().get("has_dependents"))
            self.assertEqual(blocked.json()["dependents"][0]["name"], "Parent Flow")
            self.assertTrue((service.pipelines.folder / "pipe_child.json").is_file())

            # Truthy non-boolean confirm_dependents ("false", 1) must be rejected with 409.
            for bad_flag in ("false", 1, False):
                bad_resp = client.post(
                    "/api/pipelines",
                    json={
                        "action": "delete",
                        "id": "pipe_child",
                        "expected_draft_rev": restored["draft_rev"],
                        "expected_revision": restored["revision"],
                        "confirm_dependents": bad_flag,
                        "confirmed_dependent_ids": ["pipe_parent"],
                    },
                )
                self.assertEqual(bad_resp.status_code, 409)
            self.assertTrue((service.pipelines.folder / "pipe_child.json").is_file())

            # Deleting with a new unconfirmed dependent returns 409 with updated list.
            parent2 = dict(parent_graph, id="pipe_parent2", name="Parent Flow 2")
            service.pipelines.command({"action": "save", "graph": parent2})
            stale_deps = client.post(
                "/api/pipelines",
                json={
                    "action": "delete",
                    "id": "pipe_child",
                    "expected_draft_rev": restored["draft_rev"],
                    "expected_revision": restored["revision"],
                    "confirm_dependents": True,
                    "confirmed_dependent_ids": ["pipe_parent"],
                },
            )
            self.assertEqual(stale_deps.status_code, 409)
            self.assertEqual({d["id"] for d in stale_deps.json()["dependents"]}, {"pipe_parent", "pipe_parent2"})
            self.assertTrue((service.pipelines.folder / "pipe_child.json").is_file())

            # Deleting with confirm_dependents=True and all confirmed_dependent_ids succeeds.
            ok = client.post(
                "/api/pipelines",
                json={
                    "action": "delete",
                    "id": "pipe_child",
                    "expected_draft_rev": restored["draft_rev"],
                    "expected_revision": restored["revision"],
                    "confirm_dependents": True,
                    "confirmed_dependent_ids": ["pipe_parent", "pipe_parent2"],
                },
            )
            self.assertEqual(ok.status_code, 200)
            self.assertFalse((service.pipelines.folder / "pipe_child.json").is_file())
            self.assertTrue(media.is_file())

            # Deleting unpublished draft preserves History media and blocks stale autosave recreate.
            draft_info = [r for r in service.pipelines.library() if r["id"] == "pipe_draft_only"][0]
            draft_rec = service.pipelines.command({
                "action": "delete",
                "id": "pipe_draft_only",
                "expected_draft_rev": draft_info["draft_rev"],
                "expected_revision": None,
            })
            self.assertTrue(draft_rec["deleted"])
            with self.assertRaises(ConflictError) as ctx:
                service.pipelines.command({
                    "action": "save",
                    "graph": draft_only,
                    "expected_draft_rev": None,
                    "expected_exists": True,
                })
            self.assertTrue(ctx.exception.payload.get("deleted"))
            self.assertTrue(media.is_file())

    def test_pipeline_safe_delete_draft_and_stale_full_delete(self):
        from plugins.studio.pipelines import write_json

        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            service.list_catalog = lambda: {
                "models": [{
                    "model_type": "m1",
                    "media_type": "image",
                    "capabilities": {"text": True},
                    "availability": {"status": "available"},
                }],
            }
            client = TestClient(create_app(service))
            base = {
                "id": "pipe_safe_del",
                "name": "Initial Draft",
                "description": "",
                "nodes": [
                    {"id": "p", "type": "input.text", "label": "Prompt", "x": 0, "y": 0, "local": {"value": "v1"}, "links": {}, "required": True},
                    {"id": "t", "type": "t2i", "label": "Image", "x": 260, "y": 0, "local": {"model_type": "m1", "prompt": "", "seed": -1, "quality": "balanced"}, "links": {"prompt": "p"}, "required": False},
                    {"id": "o", "type": "out.image", "label": "Out", "x": 520, "y": 0, "local": {}, "links": {"media": "t"}, "required": False},
                ],
            }

            # 1. Missing expected_draft_rev is rejected.
            rec1 = service.pipelines.command({"action": "save", "graph": base})
            self.assertEqual(client.post("/api/pipelines", json={"action": "delete_draft", "id": "pipe_safe_del"}).status_code, 400)

            # 2. Stale delete_draft after modification returns 409 and preserves newer draft.
            rec2 = service.pipelines.command({
                "action": "save",
                "graph": dict(base, name="Updated Draft"),
                "expected_draft_rev": rec1["draft_rev"],
                "expected_exists": True,
            })
            stale_mod = client.post(
                "/api/pipelines",
                json={"action": "delete_draft", "id": "pipe_safe_del", "expected_draft_rev": rec1["draft_rev"]},
            )
            self.assertEqual(stale_mod.status_code, 409)
            self.assertEqual(service.pipelines.library()[0]["draft"]["name"], "Updated Draft")

            # 3. Active run blocks delete_draft.
            service.pipelines.running.add("pipe_safe_del")
            try:
                blocked_run = client.post(
                    "/api/pipelines",
                    json={"action": "delete_draft", "id": "pipe_safe_del", "expected_draft_rev": rec2["draft_rev"]},
                )
                self.assertEqual(blocked_run.status_code, 400)
            finally:
                service.pipelines.running.discard("pipe_safe_del")

            # 4. Stale delete_draft after publication returns 409 (published: True) and does NOT delete.
            pub = service.pipelines.command({
                "action": "publish",
                "graph": dict(base, name="Published Copy"),
                "expected_draft_rev": rec2["draft_rev"],
                "expected_exists": True,
            })
            stale_pub = client.post(
                "/api/pipelines",
                json={"action": "delete_draft", "id": "pipe_safe_del", "expected_draft_rev": rec2["draft_rev"]},
            )
            self.assertEqual(stale_pub.status_code, 409)
            self.assertTrue(stale_pub.json().get("published"))
            self.assertTrue((service.pipelines.folder / "pipe_safe_del.json").is_file())

            # 5. Stale full delete (wrong revision or wrong draft_rev) returns 409 and preserves pipeline.
            stale_full_pub = client.post(
                "/api/pipelines",
                json={
                    "action": "delete",
                    "id": "pipe_safe_del",
                    "expected_draft_rev": pub["draft_rev"],
                    "expected_revision": "wrong_rev",
                },
            )
            self.assertEqual(stale_full_pub.status_code, 409)
            self.assertTrue((service.pipelines.folder / "pipe_safe_del.json").is_file())

            stale_full_draft = client.post(
                "/api/pipelines",
                json={
                    "action": "delete",
                    "id": "pipe_safe_del",
                    "expected_draft_rev": rec1["draft_rev"],
                    "expected_revision": pub["revision"],
                },
            )
            self.assertEqual(stale_full_draft.status_code, 409)
            self.assertTrue((service.pipelines.folder / "pipe_safe_del.json").is_file())

            # 6. Safe deletion of an unchanged unpublished draft succeeds.
            clean_draft = dict(base, id="pipe_clean_del", name="Clean Draft")
            clean_rec = service.pipelines.command({"action": "save", "graph": clean_draft})
            ok_del = client.post(
                "/api/pipelines",
                json={"action": "delete_draft", "id": "pipe_clean_del", "expected_draft_rev": clean_rec["draft_rev"]},
            )
            self.assertEqual(ok_del.status_code, 200)
            self.assertFalse((service.pipelines.folder / "pipe_clean_del.json").is_file())

            # 7. Legacy unversioned draft (no draft_rev) deletes cleanly with expected_draft_rev=None.
            legacy_path = service.pipelines.folder / "pipe_legacy_del.json"
            write_json(legacy_path, {"id": "pipe_legacy_del", "draft": dict(base, id="pipe_legacy_del", name="Legacy"), "enabled": False})
            legacy_ok = client.post(
                "/api/pipelines",
                json={"action": "delete_draft", "id": "pipe_legacy_del", "expected_draft_rev": None},
            )
            self.assertEqual(legacy_ok.status_code, 200)
            self.assertFalse(legacy_path.is_file())

            # 8. Legacy full delete missing expected_draft_rev and/or expected_revision is rejected.
            self.assertEqual(client.post("/api/pipelines", json={"action": "delete", "id": "pipe_safe_del"}).status_code, 400)
            self.assertEqual(client.post("/api/pipelines", json={"action": "delete", "id": "pipe_safe_del", "expected_draft_rev": pub["draft_rev"]}).status_code, 400)
            self.assertEqual(client.post("/api/pipelines", json={"action": "delete", "id": "pipe_safe_del", "expected_revision": pub["revision"]}).status_code, 400)
            self.assertTrue((service.pipelines.folder / "pipe_safe_del.json").is_file())

            # 9. Unpublished child draft referenced by another draft requires confirm_dependents & preserves revision check.
            child_draft = dict(base, id="pipe_u_child", name="Unpub Child")
            child_rec = service.pipelines.command({"action": "save", "graph": child_draft})
            parent_draft = {
                "id": "pipe_u_parent",
                "name": "Unpub Parent",
                "description": "",
                "nodes": [
                    {"id": "p", "type": "input.text", "label": "Prompt", "x": 0, "y": 0, "local": {"value": "hi"}, "links": {}, "required": True},
                    {"id": "sub", "type": "pipeline", "label": "Child", "x": 260, "y": 0, "local": {"pipeline_id": "pipe_u_child"}, "links": {"in_p": "p"}, "required": False},
                    {"id": "o", "type": "out.image", "label": "Out", "x": 520, "y": 0, "local": {}, "links": {"media": "sub"}, "required": False},
                ],
            }
            service.pipelines.command({"action": "save", "graph": parent_draft})
            # Without confirm_dependents -> 409 naming parent; both drafts stay intact.
            dep_block = client.post(
                "/api/pipelines",
                json={"action": "delete_draft", "id": "pipe_u_child", "expected_draft_rev": child_rec["draft_rev"]},
            )
            self.assertEqual(dep_block.status_code, 409)
            self.assertTrue(dep_block.json().get("has_dependents"))
            self.assertEqual(dep_block.json()["dependents"][0]["name"], "Unpub Parent")
            self.assertTrue((service.pipelines.folder / "pipe_u_child.json").is_file())
            self.assertTrue((service.pipelines.folder / "pipe_u_parent.json").is_file())

            # Revision changed between warning and confirmation -> 409 even with confirm_dependents=True.
            child_rec2 = service.pipelines.command({
                "action": "save",
                "graph": dict(child_draft, name="Unpub Child v2"),
                "expected_draft_rev": child_rec["draft_rev"],
                "expected_exists": True,
            })
            stale_confirm = client.post(
                "/api/pipelines",
                json={
                    "action": "delete_draft",
                    "id": "pipe_u_child",
                    "expected_draft_rev": child_rec["draft_rev"],
                    "confirm_dependents": True,
                },
            )
            self.assertEqual(stale_confirm.status_code, 409)
            self.assertTrue((service.pipelines.folder / "pipe_u_child.json").is_file())
            self.assertTrue((service.pipelines.folder / "pipe_u_parent.json").is_file())

            # Truthy non-boolean confirm_dependents ("false", 1) rejected with 409 on delete_draft.
            for bad_flag in ("false", 1, False):
                bad_draft = client.post(
                    "/api/pipelines",
                    json={
                        "action": "delete_draft",
                        "id": "pipe_u_child",
                        "expected_draft_rev": child_rec2["draft_rev"],
                        "confirm_dependents": bad_flag,
                        "confirmed_dependent_ids": ["pipe_u_parent"],
                    },
                )
                self.assertEqual(bad_draft.status_code, 409)
            self.assertTrue((service.pipelines.folder / "pipe_u_child.json").is_file())

            # New dependent added between warning and confirmation -> 409 with updated dependency list.
            parent_draft2 = dict(parent_draft, id="pipe_u_parent2", name="Unpub Parent 2")
            service.pipelines.command({"action": "save", "graph": parent_draft2})
            stale_draft_deps = client.post(
                "/api/pipelines",
                json={
                    "action": "delete_draft",
                    "id": "pipe_u_child",
                    "expected_draft_rev": child_rec2["draft_rev"],
                    "confirm_dependents": True,
                    "confirmed_dependent_ids": ["pipe_u_parent"],
                },
            )
            self.assertEqual(stale_draft_deps.status_code, 409)
            self.assertEqual({d["id"] for d in stale_draft_deps.json()["dependents"]}, {"pipe_u_parent", "pipe_u_parent2"})
            self.assertTrue((service.pipelines.folder / "pipe_u_child.json").is_file())

            # Confirmed deletion with matching draft_rev and complete confirmed_dependent_ids succeeds.
            ok_confirm = client.post(
                "/api/pipelines",
                json={
                    "action": "delete_draft",
                    "id": "pipe_u_child",
                    "expected_draft_rev": child_rec2["draft_rev"],
                    "confirm_dependents": True,
                    "confirmed_dependent_ids": ["pipe_u_parent", "pipe_u_parent2"],
                },
            )
            self.assertEqual(ok_confirm.status_code, 200)
            self.assertFalse((service.pipelines.folder / "pipe_u_child.json").is_file())
            self.assertTrue((service.pipelines.folder / "pipe_u_parent.json").is_file())
