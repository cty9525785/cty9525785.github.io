import os
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from tools.content import OtherPub, Segment, SourceMovie, Tile, TileInput, load_papers, movie_file, poster_file
from tools.media import GRAPHS, Job, check_tile, ffmpeg_args, graph_speeds, other_tile_args, plan_jobs, tile_args
from tools.mp4meta import probe

ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / "media"
MIB = 1024 * 1024
# Decoding frames needs ffmpeg: set FFMPEG to its path, or put it on PATH.
FFMPEG = os.environ.get("FFMPEG") or shutil.which("ffmpeg")


class PlanJobsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.papers, _ = load_papers(ROOT / "content" / "papers.toml")

    def make_sources(self, folder: Path, skip: str = "") -> None:
        for paper in self.papers:
            for movie in paper.movies:
                if movie.source and movie.source != skip:
                    (folder / movie.source).write_bytes(b"x")

    def test_plan_jobs_names(self):
        with tempfile.TemporaryDirectory() as src, tempfile.TemporaryDirectory() as root:
            self.make_sources(Path(src))
            jobs = plan_jobs(self.papers, [Path(src)], Path(root))
            by_dst = {job.dst.relative_to(root).as_posix(): job for job in jobs}
            job = by_dst["media/stiffness-driven-control/movie-s4.mp4"]
            self.assertEqual(job.src.name, "sciadv.aeg3346_movie_s4.mp4")
            self.assertEqual(job.process, "remux")
            self.assertEqual(by_dst["media/scale-inspired-robotic-structures/movie-s2.mp4"].process, "remux")
            # The IJMS camera recordings are not published: the page shows their trimmed clips instead.
            self.assertNotIn("media/programmable-morphing-structure/movie-4.mp4", by_dst)
            self.assertEqual(len(jobs), 12 + 4)
            linked = [replace(p, media_mode="link") if p.slug == "stiffness-driven-control" else p for p in self.papers]
            self.assertEqual(len(plan_jobs(linked, [Path(src)], Path(root))), 12)  # link-mode movies stay on the journal's site

    def test_camera_movies_lose_their_sound(self):
        # Raw lab recordings can catch voices, so their web copies are silent.
        args = ffmpeg_args(Job(Path("in.mp4"), Path("out.mp4"), "silent1080"), "ffmpeg")
        self.assertIn("-an", args)
        self.assertNotIn("0:a?", args)
        self.assertIn("scale=-2:1080", args)
        self.assertIn("-map_metadata", args)

    def test_tile_args(self):
        paper = next(p for p in self.papers if p.slug == "scale-inspired-robotic-structures")
        folder = MEDIA / paper.slug
        args = tile_args(paper, folder, MEDIA / "loop.mp4", "ffmpeg")
        inputs = [args[i + 1] for i, a in enumerate(args) if a == "-i"]
        self.assertEqual([Path(p).name for p in inputs],
                         ["movie-s11.mp4", "movie-s11.mp4", "movie-s4.mp4", "movie-s5.mp4", "movie-s6.mp4"])
        self.assertEqual(args[args.index("-i") - 4:args.index("-i")], ["-ss", "7.00", "-t", "8.00"])
        self.assertEqual(args[args.index("-/filter_complex") + 1], str(GRAPHS / "scale-inspired-robotic-structures.graph"))
        self.assertEqual(args[args.index("-map") + 1], "[out]")
        self.assertIn("-an", args)


    def test_tile_from_an_unpublished_movie_reads_the_original(self):
        paper = next(p for p in self.papers if p.slug == "programmable-morphing-structure")
        with tempfile.TemporaryDirectory() as src:
            self.make_sources(Path(src))
            args = tile_args(paper, MEDIA / paper.slug, MEDIA / "loop.mp4", "ffmpeg", [Path(src)])
            inputs = [args[i + 1] for i, a in enumerate(args) if a == "-i"]
            self.assertEqual(inputs, [str(Path(src) / "MVI_7208.MP4")] * 2)

    def test_other_tile_args_read_the_published_movies(self):
        # Co-authored rows have no page movies, so their loops are cut straight from the published ones.
        pub = OtherPub("b", ["B. Author", "T. Chen"], 2, "X", "Y 1, 1 (2024)", "10.1/y", "O.", "draft", "",
                       tile=Tile("clip", "b.graph", [TileInput("S2", 1.0, 6.0)], [Segment(0.0, 2.0)]),
                       movies=[SourceMovie("S2", "B 2024 J - Movie S2.mp4", 2.0)])
        with tempfile.TemporaryDirectory() as empty, tempfile.TemporaryDirectory() as src:
            (Path(src) / "B 2024 J - Movie S2.mp4").write_bytes(b"x")
            args = other_tile_args(pub, [Path(empty), Path(src)], MEDIA / "loop.mp4", "ffmpeg")
            inputs = [args[i + 1] for i, a in enumerate(args) if a == "-i"]
            self.assertEqual(inputs, [str(Path(src) / "B 2024 J - Movie S2.mp4")])
        self.assertEqual(args[args.index("-i") - 4:args.index("-i")], ["-ss", "1.00", "-t", "6.00"])
        self.assertEqual(args[args.index("-/filter_complex") + 1], str(GRAPHS / "b.graph"))
        check_tile(pub, "[0:v]setpts=(PTS-STARTPTS)/1,fps=30[out]")  # the movie's own 2x speed counts
        with self.assertRaises(ValueError):
            check_tile(pub, "[0:v]setpts=(PTS-STARTPTS)/2,fps=30[out]")

    def test_first_folder_with_the_file_wins(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b, tempfile.TemporaryDirectory() as root:
            self.make_sources(Path(b))
            (Path(a) / "sciadv.aeg3346_movie_s1.mp4").write_bytes(b"y")
            jobs = plan_jobs(self.papers, [Path(a), Path(b)], Path(root))
            src = {job.dst.name: job.src for job in jobs if "stiffness-driven-control" in job.dst.as_posix()}
            self.assertEqual(src["movie-s1.mp4"].parent, Path(a))
            self.assertEqual(src["movie-s2.mp4"].parent, Path(b))

    def test_missing_source_raises(self):
        with tempfile.TemporaryDirectory() as src, tempfile.TemporaryDirectory() as root:
            self.make_sources(Path(src), skip="scirobotics.adl0307_movie_S7.mp4")
            with self.assertRaises(FileNotFoundError):
                plan_jobs(self.papers, [Path(src)], Path(root))


class TileSpeedTest(unittest.TestCase):
    """The tile label states each part's true speed, so the graph may change speed only in ways this check reads."""

    @classmethod
    def setUpClass(cls):
        cls.papers, _ = load_papers(ROOT / "content" / "papers.toml")

    def test_graph_speeds(self):
        self.assertEqual(graph_speeds("[0:v]crop=10:10:0:0,setpts=(PTS-STARTPTS)/4,scale=480:480[out]"), {0: 4.0})
        self.assertEqual(graph_speeds("[0:v]crop=8:8:0:'2+3*pow(min(t/4,1),2)',scale=48:48[a];[a]fade=t=out:st=1:d=1[out]"),
                         {0: 1.0})
        # A wide shot padded to a square on its own background color: padding cannot change speed.
        self.assertEqual(graph_speeds("[0:v]crop=16:9:0:0,pad=16:16:0:3:black,setpts=(PTS-STARTPTS)/5[out]"), {0: 5.0})
        # Holding a piece's last frame and joining pieces end to end add time but cannot change the footage's speed.
        self.assertEqual(graph_speeds("[0:v]setpts=(PTS-STARTPTS)/5,tpad=stop_mode=clone:stop_duration=0.8[a];"
                                      "[1:v]setpts=(PTS-STARTPTS)/5[b];[a][b]concat=n=2:v=1:a=0[out]"), {0: 5.0, 1: 5.0})
        # A black point set so a scene's background matches its padding: a color change cannot change speed.
        self.assertEqual(graph_speeds("[0:v]colorlevels=rimin=0.08:gimin=0.08:bimin=0.08,setpts=(PTS-STARTPTS)/5[out]"),
                         {0: 5.0})
        bad = {
            "other setpts form": "[0:v]setpts=0.5*PTS[out]",
            "two setpts": "[0:v]setpts=(PTS-STARTPTS)/2,setpts=(PTS-STARTPTS)/2[out]",
            "setpts after mixing": "[0:v]scale=48:48[a];[a]setpts=(PTS-STARTPTS)/2[out]",
            "unknown filter": "[0:v]minterpolate=fps=60[out]",
        }
        for name, graph in bad.items():
            with self.subTest(name), self.assertRaises(ValueError):
                graph_speeds(graph)

    def test_every_clip_label_matches_its_graph(self):
        for paper in self.papers:
            if paper.tile is not None and paper.tile.kind == "clip":
                with self.subTest(paper.slug):
                    check_tile(paper, (GRAPHS / paper.tile.graph).read_text(encoding="utf-8"))

    def test_check_tile_catches_a_wrong_label(self):
        paper = next(p for p in self.papers if p.slug == "stiffness-driven-control")
        wrong = replace(paper, tile=replace(paper.tile, segments=[Segment(0.0, 5.0)]))  # forgets S2's own 10x
        with self.assertRaises(ValueError):
            check_tile(wrong, (GRAPHS / paper.tile.graph).read_text(encoding="utf-8"))

    def test_label_switches_on_a_black_frame(self):
        # The label changes when the footage changes speed; that cut must fall on black, not on live footage.
        if FFMPEG is None:
            self.skipTest("ffmpeg not found; set FFMPEG")
        for paper in self.papers:
            if paper.tile is None:
                continue
            for segment in paper.tile.segments[1:]:
                with self.subTest(f"{paper.slug} at {segment.at}"):
                    raw = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{segment.at + 0.02:.3f}",
                                          "-i", str(MEDIA / paper.slug / "loop.mp4"), "-frames:v", "1",
                                          "-vf", "format=gray", "-f", "rawvideo", "-"],
                                         capture_output=True, check=True).stdout
                    self.assertTrue(raw)
                    self.assertLess(sum(raw) / len(raw), 10)


class MediaOutputTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.papers, _ = load_papers(ROOT / "content" / "papers.toml")

    def test_outputs_web_ready(self):
        for paper in self.papers:
            if paper.media_mode != "embed":
                continue
            for movie in paper.movies:
                if not movie.publish:
                    self.assertFalse((MEDIA / paper.slug / movie_file(movie)).exists(), movie.id)
                    continue
                with self.subTest(f"{paper.slug} {movie.id}"):
                    path = MEDIA / paper.slug / movie_file(movie)
                    info = probe(path)
                    self.assertTrue(info.faststart)
                    self.assertLessEqual(info.height, 1080)
                    self.assertLessEqual(path.stat().st_size, 100 * MIB)
                    self.assertTrue((MEDIA / paper.slug / poster_file(movie)).stat().st_size > 0)

    def test_probe_known_values(self):
        # Hand-checked against the source file: Sci. Robot. S1 is 172.8 s of silent 1080p.
        sails = probe(MEDIA / "scale-inspired-robotic-structures" / "movie-s1.mp4")
        self.assertAlmostEqual(sails.duration, 172.8, delta=0.2)
        self.assertEqual((sails.width, sails.height, sails.has_audio), (1920, 1080, False))

    def test_loops_end_without_a_cut(self):
        # Tianyu saw a frame of a title card at the end of the Science Robotics loop: a clip ran into its movie's next
        # scene. A fade only dims the picture, so consecutive frames stay correlated; a cut to new content does not.
        if FFMPEG is None:
            self.skipTest("ffmpeg not found; set FFMPEG")
        import numpy as np
        n = 64
        for loop in sorted(MEDIA.glob("*/loop.mp4")):
            raw = subprocess.run([FFMPEG, "-v", "error", "-sseof", "-0.6", "-i", str(loop), "-vf",
                                  f"scale={n}:{n},format=gray", "-f", "rawvideo", "-"],
                                 capture_output=True, check=True).stdout
            frames = np.frombuffer(raw, np.uint8).reshape(-1, n, n).astype(float)
            for band in range(4):  # a tile may stack several clips, so each horizontal band is checked alone
                rows = frames[:, band * n // 4:(band + 1) * n // 4].reshape(len(frames), -1)
                for i, (a, b) in enumerate(zip(rows[:-1], rows[1:])):
                    if a.std() >= 4 and b.std() >= 4:  # skip the near-black end of a fade
                        with self.subTest(loop.parent.name, band=band, frame=i):
                            self.assertGreater(np.corrcoef(a, b)[0, 1], 0.5)

    def test_gripper_holds_each_lifted_object(self):
        # Tianyu: "can you let the object after being lifted wait a bit long? now it's too fast to move to the next
        # object". Each grasped object is held, lifted, for a moment: a still stretch of at least 0.6 s.
        if FFMPEG is None:
            self.skipTest("ffmpeg not found; set FFMPEG")
        import numpy as np
        raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(MEDIA / "stiffness-driven-control" / "loop.mp4"),
                              "-vf", "scale=96:96,format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        frames = np.frombuffer(raw, np.uint8).reshape(-1, 96, 96).astype(float)
        still = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2)) < 0.4
        runs, length = [], 0
        for s in list(still) + [False]:
            if s:
                length += 1
            elif length:
                runs.append(length)
                length = 0
        self.assertGreaterEqual(sum(1 for r in runs if r >= 18), 7)  # all seven objects

    def test_gripper_lifts_every_object(self):
        # Tianyu: "in the gripper loop why the bear only got touched and not lifted". Movie S2 lifts the bear from
        # 87.65 s; its last frame is 88.22 s, then the apple's scene starts at 88.24 s. Every piece ends on its
        # lifted frame and holds it.
        paper = next(p for p in self.papers if p.slug == "stiffness-driven-control")
        bear = paper.tile.inputs[2]
        self.assertAlmostEqual(bear.start + bear.duration, 88.23, places=2)
        graph = (ROOT / "tools" / "tiles" / "stiffness-driven-control.graph").read_text(encoding="utf-8")
        chains = graph.strip().split(";")[:-1]
        self.assertEqual(len(chains), 7)
        for i, chain in enumerate(chains):
            self.assertIn("tpad=stop_mode=clone:stop_duration=0.8", chain, i)

    def test_gripper_sits_in_black(self):
        # Tianyu: the gripper was "still zoomed too much, it would be better to have more black surrounding".
        # Bright pixels (the gripper and what it holds) stay clear of the sides and the bottom; the rod may reach
        # the top edge. The movie's white object labels under the gripper start at 0.737 of the height.
        if FFMPEG is None:
            self.skipTest("ffmpeg not found; set FFMPEG")
        import numpy as np
        n = 240
        raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(MEDIA / "stiffness-driven-control" / "loop.mp4"),
                              "-vf", f"scale={n}:{n},format=rgb24", "-f", "rawvideo", "-"],  # every frame
                             capture_output=True, check=True).stdout
        frames = np.frombuffer(raw, np.uint8).reshape(-1, n, n, 3)
        ys, xs = np.nonzero((frames.max(axis=3) > 110).any(axis=0))
        self.assertGreaterEqual(xs.min() / n, 0.15)
        self.assertLessEqual(xs.max() / n, 0.85)
        self.assertLessEqual(ys.max() / n, 0.735)
        # The square runs past the movie's bottom edge (0.83 of the height) into padding: no visible step there.
        gray = frames.astype(float).mean(axis=3)
        above = gray[:, int(0.79 * n):int(0.82 * n), :int(0.2 * n)].mean(axis=(1, 2))
        below = gray[:, int(0.86 * n):int(0.98 * n), :int(0.2 * n)].mean(axis=(1, 2))
        self.assertLessEqual(float(np.abs(above - below).max()), 4)

    def test_loops(self):
        _, others = load_papers(ROOT / "content" / "papers.toml")
        for paper in self.papers + others:
            if paper.tile is None:
                continue
            with self.subTest(paper.slug):
                path = MEDIA / paper.slug / "loop.mp4"
                info = probe(path)
                self.assertFalse(info.has_audio)
                self.assertEqual((info.width, info.height), (480, 480))  # fills the square home page tile
                self.assertGreaterEqual(info.duration, 4.0)
                self.assertLessEqual(info.duration, 13.0)  # the gripper's, with seven objects each held, runs 12.3 s
                self.assertLessEqual(path.stat().st_size, 2_500_000)
                self.assertTrue((MEDIA / paper.slug / "loop-poster.jpg").stat().st_size > 0)

    def test_coauthored_slide_clips(self):
        # Tianyu (2026-11-05): clips from the papers' movies on these slides, square and sharp like the first slide's,
        # and each with its poster over it until it plays.
        _, others = load_papers(ROOT / "content" / "papers.toml")
        for slug in ("active-fabrics", "hierarchical-tessellation", "dual-responsive-skin", "muscle-impedance-sensors"):
            pub = next(o for o in others if o.slug == slug)
            self.assertEqual(pub.highlight_clip, "highlight", slug)
            self.assertFalse((MEDIA / slug / "thumb.jpg").exists(), slug)  # its Publications row loops a clip (test_loops)
            path = MEDIA / slug / "highlight.mp4"
            info = probe(path)
            self.assertFalse(info.has_audio, slug)
            self.assertTrue(info.faststart, slug)
            self.assertEqual((info.width, info.height), (720, 720), slug)
            self.assertGreaterEqual(info.duration, 15.0, slug)
            self.assertLessEqual(info.duration, 23.0, slug)
            self.assertLessEqual(path.stat().st_size, 4_000_000, slug)
            self.assertTrue((MEDIA / slug / "highlight-poster.jpg").stat().st_size > 0, slug)

    def test_first_slide_clip(self):
        # Tianyu (2026-11-01): the hook animation in the first research highlights slide, then the drone landing, as
        # one clip, square and sharper than the 480 px loops since it leads the page; the Publications row keeps its loop.
        # Then (2026-11-02) "can you also add the moving robots to the clip": the crawling and swimming robot follows.
        paper = next(p for p in self.papers if p.slug == "scale-inspired-robotic-structures")
        self.assertEqual(paper.highlight_clip, "highlight")
        path = MEDIA / paper.slug / "highlight.mp4"
        info = probe(path)
        self.assertFalse(info.has_audio)
        self.assertTrue(info.faststart)
        self.assertEqual((info.width, info.height), (720, 720))
        self.assertGreaterEqual(info.duration, 23.0)
        self.assertLessEqual(info.duration, 26.0)
        self.assertLessEqual(path.stat().st_size, 2_500_000)
        self.assertTrue((MEDIA / paper.slug / "highlight-poster.jpg").stat().st_size > 0)
        self.assertEqual([p.slug for p in self.papers if p.highlight_clip], [paper.slug])
        # Tianyu: "why the last frame before moving to the second highlight is the hook again?" A fade back to the
        # first frame, there for a repeat, showed just before the slide changed. It ends on the robots, mostly black;
        # the hook's frame is pale.
        if FFMPEG is None:
            self.skipTest("ffmpeg not found; set FFMPEG")
        import numpy as np
        raw = subprocess.run([FFMPEG, "-v", "error", "-sseof", "-0.5", "-i", str(path), "-vf",
                              "scale=64:64,format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        for frame in np.frombuffer(raw, np.uint8).reshape(-1, 64, 64):
            self.assertLess(float(frame.mean()), 110)

    def test_first_slide_opens_on_black(self):
        # The hook animation is drawn on black for the home page's black band (Tianyu chose that design, 2026-11-04), so
        # the clip and its poster meet the band with no edge; the paper page keeps its own light animation.
        if FFMPEG is None:
            self.skipTest("ffmpeg not found; set FFMPEG")
        import numpy as np
        slug = MEDIA / "scale-inspired-robotic-structures"

        def gray(path, *before):
            raw = subprocess.run([FFMPEG, "-v", "error", *before, "-i", str(path), "-frames:v", "1", "-vf",
                                  "format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
            return np.frombuffer(raw, np.uint8).reshape(720, 720)

        for frame in (gray(slug / "highlight.mp4", "-ss", "0.5"), gray(slug / "highlight-poster.jpg")):
            self.assertLess(float(np.median(frame)), 12)
            for corner in (frame[:24, :24], frame[-24:, :24], frame[-24:, -24:]):
                self.assertLess(float(corner.mean()), 12)
            self.assertGreater(int(frame.max()), 200)  # the animation's bright words and lines are there

    def test_first_slide_poster_is_its_first_frame(self):
        # Tianyu (2026-12-06), seeing the waiting slide: "why the first frame is this". The poster was the hook's last
        # step ("7 Now stiff, it holds a load"), chosen when the clip played at once. Since the slideshow waits for the
        # first scroll, the poster stays up, and the clip then jumped back to step 1 when it began. The poster is now
        # the clip's own first frame, the target hook, so nothing jumps when it plays.
        if FFMPEG is None:
            self.skipTest("ffmpeg not found; set FFMPEG")
        import numpy as np
        slug = MEDIA / "scale-inspired-robotic-structures"

        def gray(path):
            raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(path), "-frames:v", "1", "-vf",
                                  "scale=180:180,format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
            return np.frombuffer(raw, np.uint8).reshape(180, 180).astype(float)

        difference = float(np.abs(gray(slug / "highlight.mp4") - gray(slug / "highlight-poster.jpg")).mean())
        self.assertLess(difference, 1.5)

    def test_first_slide_clip_says_what_it_shows(self):
        # Tianyu (2026-11-03) asked for words on the drone and on each of the three robot rows, as the footage had none.
        # The rows' top right corners are black all the way through, and the drone's top left is pale.
        if FFMPEG is None:
            self.skipTest("ffmpeg not found; set FFMPEG")
        import numpy as np
        path = MEDIA / "scale-inspired-robotic-structures" / "highlight.mp4"

        def frame(at):
            raw = subprocess.run([FFMPEG, "-v", "error", "-ss", str(at), "-i", str(path), "-frames:v", "1", "-vf",
                                  "format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
            return np.frombuffer(raw, np.uint8).reshape(720, 720)

        robots = frame(23.5)
        for top in (0, 243, 486):  # 234 px rows, 9 px apart
            corner = robots[top + 10:top + 56, 590:712]
            self.assertGreater(int(corner.max()), 200, top)  # white words
            self.assertLess(float(np.median(corner)), 40, top)  # on black
        corner = frame(15.5)[14:60, 16:250]
        self.assertLess(int(corner.min()), 70)  # dark words
        self.assertGreater(float(np.median(corner)), 130)  # on the pale curtain

    def test_media_total(self):
        total = sum(p.stat().st_size for p in MEDIA.rglob("*") if p.is_file())
        self.assertLessEqual(total, 1_000_000_000)


if __name__ == "__main__":
    unittest.main()
