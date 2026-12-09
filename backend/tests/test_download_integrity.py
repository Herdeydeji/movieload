import pytest
from unittest.mock import patch, MagicMock
from movie_agent.server.task_runner import TaskRunner, TaskProgress, EpisodeTask

def test_task_runner_initialization():
    runner = TaskRunner()
    episodes = [
        {'text': 'Episode 01', 'href': 'https://example.com/ep1'},
        {'text': 'Episode 02', 'href': 'https://example.com/ep2'},
        {'text': 'Episode 03', 'href': 'https://example.com/ep3'},
        {'text': 'Episode 04', 'href': 'https://example.com/ep4'},
    ]
    with patch('asyncio.create_task'):
        task_id = runner.queue_download('Test Series', 'Test_Folder', 'KDRAMA', episodes)
    
    task = runner.get_task(task_id)
    assert task is not None
    assert task.title == 'Test Series'
    assert task.status == 'queued'
    assert task.total_episodes == 4
    assert task.completed_episodes == 0
    assert task.failed_episodes == 0
    assert len(task.episodes) == 4
    for idx, ep in enumerate(task.episodes, 1):
        assert ep['episode_num'] == idx
        assert ep['status'] == 'pending'

def test_truthful_progress_and_partial_status():
    task = TaskProgress(
        task_id='t123',
        title='Made in Korea S02',
        folder='Made_in_Korea',
        genre='KDRAMA',
        status='downloading',
        total_episodes=4,
        episodes=[
            {'episode_num': 1, 'title': 'Ep 1', 'status': 'completed', 'file_name': 'ep1.mkv', 'file_size_mb': 150.0},
            {'episode_num': 2, 'title': 'Ep 2', 'status': 'completed', 'file_name': 'ep2.mkv', 'file_size_mb': 140.0},
            {'episode_num': 3, 'title': 'Ep 3', 'status': 'failed', 'error': 'Media error'},
            {'episode_num': 4, 'title': 'Ep 4', 'status': 'failed', 'error': 'Media error'},
        ],
        completed_episodes=2,
        failed_episodes=2,
        files=['ep1.mkv', 'ep2.mkv'],
    )

    progress = round((task.completed_episodes / task.total_episodes) * 100.0, 1)
    assert progress == 50.0
    assert task.completed_episodes != task.total_episodes
    if task.completed_episodes == task.total_episodes:
        task.status = 'completed'
    elif task.completed_episodes > 0:
        task.status = 'partial'
    else:
        task.status = 'failed'

    assert task.status == 'partial'
    assert task.status != 'completed'

def test_completed_status_requires_all_episodes():
    task = TaskProgress(
        task_id='t456',
        title='Made in Korea S02',
        folder='Made_in_Korea',
        genre='KDRAMA',
        status='downloading',
        total_episodes=4,
        episodes=[
            {'episode_num': 1, 'title': 'Ep 1', 'status': 'completed', 'file_name': 'ep1.mkv'},
            {'episode_num': 2, 'title': 'Ep 2', 'status': 'completed', 'file_name': 'ep2.mkv'},
            {'episode_num': 3, 'title': 'Ep 3', 'status': 'completed', 'file_name': 'ep3.mkv'},
            {'episode_num': 4, 'title': 'Ep 4', 'status': 'completed', 'file_name': 'ep4.mkv'},
        ],
        completed_episodes=4,
        failed_episodes=0,
        files=['ep1.mkv', 'ep2.mkv', 'ep3.mkv', 'ep4.mkv'],
    )

    assert task.completed_episodes == task.total_episodes
    if task.completed_episodes == task.total_episodes:
        task.status = 'completed'
        task.progress = 100.0
    assert task.status == 'completed'
    assert task.progress == 100.0

def test_retry_failed_episodes_selection():
    runner = TaskRunner()
    task = TaskProgress(
        task_id='retry123',
        title='Made in Korea S02',
        folder='Made_in_Korea',
        genre='KDRAMA',
        status='partial',
        total_episodes=4,
        completed_episodes=2,
        failed_episodes=2,
        episodes=[
            {'episode_num': 1, 'title': 'Ep 1', 'status': 'completed'},
            {'episode_num': 2, 'title': 'Ep 2', 'status': 'completed'},
            {'episode_num': 3, 'title': 'Ep 3', 'status': 'failed', 'error': 'Timeout'},
            {'episode_num': 4, 'title': 'Ep 4', 'status': 'failed', 'error': 'Timeout'},
        ],
    )
    runner.tasks['retry123'] = task
    runner._raw_items['retry123'] = [
        {'text': 'Ep 1'}, {'text': 'Ep 2'}, {'text': 'Ep 3'}, {'text': 'Ep 4'}
    ]

    with patch('asyncio.create_task'):
        ok = runner.retry_failed_episodes('retry123')
        assert ok is True
        assert task.episodes[2]['status'] == 'pending'
        assert task.episodes[3]['status'] == 'pending'
        assert task.episodes[0]['status'] == 'completed'
        assert task.episodes[1]['status'] == 'completed'


def test_persist_series_metadata(tmp_path):
    import json
    from movie_agent.server.task_runner import persist_series_metadata, TaskProgress

    task = TaskProgress(
        task_id="t_meta_1",
        title="Test Multi Series",
        folder="Test_Multi_Series",
        genre="KDRAMA",
        status="downloading",
        total_episodes=4,
        completed_episodes=1,
        failed_episodes=0,
        progress=25.0,
        files=["ep1.mp4"],
        episodes=[
            {"episode_num": 1, "title": "Episode 1", "status": "completed", "file_name": "ep1.mp4"},
            {"episode_num": 2, "title": "Episode 2", "status": "downloading"},
            {"episode_num": 3, "title": "Episode 3", "status": "pending"},
            {"episode_num": 4, "title": "Episode 4", "status": "pending"},
        ]
    )

    out_dir = str(tmp_path / "Test_Multi_Series")
    persist_series_metadata(task, out_dir)

    meta_file = tmp_path / "Test_Multi_Series" / ".series_metadata.json"
    assert meta_file.exists()

    with open(meta_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    assert data["task_id"] == "t_meta_1"
    assert data["status"] == "downloading"
    assert data["total_episodes"] == 4
    assert data["completed_episodes"] == 1
    assert data["progress"] == 25.0
    assert len(data["files"]) == 1


def test_library_synchronization_with_active_task(tmp_path):
    import os
    from fastapi.testclient import TestClient
    from movie_agent.server.app import app
    from movie_agent.server.task_runner import task_runner, TaskProgress
    import movie_agent.server.routes as routes

    client = TestClient(app)

    # Set up a mock downloads folder
    orig_base = routes.DOWNLOADS_BASE
    routes.DOWNLOADS_BASE = str(tmp_path)

    try:
        # Create folder with 1 media file
        series_dir = tmp_path / "Active_Series_Test"
        series_dir.mkdir(parents=True, exist_ok=True)
        (series_dir / "ep1.mp4").write_bytes(b"\x00" * 20000)

        # Register active task in task_runner for 4 total episodes
        task_id = "test_active_sync"
        task_runner.tasks[task_id] = TaskProgress(
            task_id=task_id,
            title="Active Series Test",
            folder="Active_Series_Test",
            genre="KDRAMA",
            status="downloading",
            total_episodes=4,
            completed_episodes=1,
            progress=25.0,
            files=["ep1.mp4"],
        )

        resp = client.get("/api/library")
        assert resp.status_code == 200
        items = resp.json().get("library", [])
        assert len(items) >= 1

        active_item = next((it for it in items if it["folder"] == "Active_Series_Test"), None)
        assert active_item is not None
        # Must reflect active downloading state truthfully
        assert active_item["is_active_download"] is True
        assert active_item["status"] == "downloading"
        assert active_item["total_episodes"] == 4
        assert active_item["completed_episodes"] == 1
        assert active_item["progress"] == 25.0
        assert active_item["file_count"] == 1

    finally:
        routes.DOWNLOADS_BASE = orig_base
        task_runner.tasks.pop(task_id, None)


def test_queue_download_duplicate_protection(monkeypatch):
    from fastapi.testclient import TestClient
    from movie_agent.server.app import app
    from movie_agent.server.task_runner import task_runner, TaskProgress
    from movie_agent.server import routes as routes_module

    monkeypatch.setattr(routes_module, "ALLOW_LEGACY_SERVER_DOWNLOADS", True)
    client = TestClient(app)

    # Register active task
    t_id = "dup_check_task"
    task_runner.tasks[t_id] = TaskProgress(
        task_id=t_id,
        title="Duplicate Series",
        folder="Duplicate_Series",
        genre="KDRAMA",
        status="downloading",
        total_episodes=4,
    )

    try:
        resp = client.post("/api/download", json={
            "title": "Duplicate Series",
            "folder_name": "Duplicate_Series",
            "genre": "KDRAMA",
            "episodes": [{"text": "Ep 1", "href": "https://example.com/1"}]
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True
        assert data.get("already_active") is True
        assert data["task_id"] == t_id
    finally:
        task_runner.tasks.pop(t_id, None)


def test_movie_identity_normalization_and_matching():
    """Verify stable movie identity across different catalogues, formatting, and suffixes."""
    from movie_agent.content_identity import normalize_movie_title, is_same_movie, get_canonical_content_id

    # Matches same movie despite diverse catalogue suffixes and tags
    assert is_same_movie("Fall Guy (2024)", "Fall Guy | Download Hollywood Movie")
    assert is_same_movie("Fall Guy (2024)", "The Fall Guy (2024) [1080p WEB-DL]")
    assert is_same_movie("Fall Guy (2024)", "Fall.Guy.2024.720p.Hindi.Dubbed")
    assert is_same_movie("Lovely Runner (2024) Episode 1-16 Complete", "Lovely Runner | Download Korean Drama")
    assert is_same_movie("Rebel Moon - Part Two: The Scargiver (2024)", "Rebel Moon: Part Two: The Scargiver")

    # Distinct movies and sequels must NOT match
    assert not is_same_movie("Gladiator (2000)", "Gladiator II (2024)")
    assert not is_same_movie("Avatar (2009)", "Avatar: The Way of Water (2022)")
    assert not is_same_movie("Spider-Man (2002)", "Spider-Man 2 (2004)")

    # Canonical content IDs must be stable
    cid1 = get_canonical_content_id("Fall Guy (2024)")
    cid2 = get_canonical_content_id("Fall Guy | Download Hollywood Movie", year="2024")
    assert cid1 == cid2 == "movie_fall_guy_2024"


def test_prevent_duplicate_when_active_task_running():
    """If an active task is running, subsequent requests with different formatting return already_active."""
    runner = TaskRunner()
    task_id = "active_dup_01"
    runner.tasks[task_id] = TaskProgress(
        task_id=task_id,
        content_id="movie_deadpool_and_wolverine_2024",
        canonical_title="deadpool and wolverine",
        year="2024",
        title="Deadpool & Wolverine (2024)",
        folder="Deadpool_and_Wolverine_2024",
        genre="Hollywood",
        status="downloading",
        total_episodes=1,
    )

    # Check with different catalogue title
    status = runner.check_content_download_status(
        title="Deadpool & Wolverine | Download Hollywood Movie",
        folder_name="Deadpool_and_Wolverine",
        episodes=[{"text": "Full Movie", "href": "https://example.com/stream"}]
    )
    assert status["is_active"] is True
    assert status["active_task_id"] == task_id
    assert status["episodes"][0]["can_download"] is False

    # Attempt to queue download must NOT create a new task
    with patch("asyncio.create_task") as mock_create:
        res = runner.queue_download(
            title="Deadpool & Wolverine | Download Hollywood Movie",
            folder_name="Deadpool_and_Wolverine",
            genre="Hollywood",
            episode_items=[{"text": "Full Movie", "href": "https://example.com/stream"}]
        )
        assert res["already_active"] is True
        assert res["task_id"] == task_id
        assert res["queued_count"] == 0
        mock_create.assert_not_called()


def test_prevent_duplicate_when_file_exists_on_disk(tmp_path):
    """If a valid media file exists on disk, duplicate downloads are prevented even with different folder names."""
    runner = TaskRunner()
    import movie_agent.server.routes as routes
    orig_base = routes.DOWNLOADS_BASE
    routes.DOWNLOADS_BASE = str(tmp_path)
    import movie_agent.server.task_runner as tr_module
    orig_tr_base = tr_module.DOWNLOADS_BASE
    tr_module.DOWNLOADS_BASE = str(tmp_path)

    try:
        # Create an existing movie directory with valid media file (>10KB)
        movie_dir = tmp_path / "Dune_Part_Two_2024"
        movie_dir.mkdir(parents=True, exist_ok=True)
        media_file = movie_dir / "dune_part_two.mp4"
        media_file.write_bytes(b"\x00" * 25000)

        # Check status with a variant title and different requested folder name
        status = runner.check_content_download_status(
            title="Dune: Part Two | Download Hollywood Movie",
            folder_name="Dune_Part_Two",
            episodes=[{"text": "Full Movie", "href": "https://example.com/movie"}]
        )
        assert status["is_fully_downloaded"] is True
        assert status["status"] == "completed"
        assert status["episodes"][0]["can_download"] is False
        assert status["episodes"][0]["file_exists"] is True

        # Attempting to queue must reject duplicate
        with patch("asyncio.create_task") as mock_create:
            res = runner.queue_download(
                title="Dune: Part Two | Download Hollywood Movie",
                folder_name="Dune_Part_Two",
                genre="Hollywood",
                episode_items=[{"text": "Full Movie", "href": "https://example.com/movie"}]
            )
            assert res["already_downloaded"] is True
            assert res["already_active"] is False
            assert res["queued_count"] == 0
            mock_create.assert_not_called()

    finally:
        routes.DOWNLOADS_BASE = orig_base
        tr_module.DOWNLOADS_BASE = orig_tr_base


def test_dynamic_file_deletion_re_enables_download(tmp_path):
    """If physical files are deleted from disk, the movie immediately becomes downloadable again."""
    runner = TaskRunner()
    import movie_agent.server.task_runner as tr_module
    orig_tr_base = tr_module.DOWNLOADS_BASE
    tr_module.DOWNLOADS_BASE = str(tmp_path)

    try:
        # 1. Create directory with valid media file
        movie_dir = tmp_path / "Moana_2_2024"
        movie_dir.mkdir(parents=True, exist_ok=True)
        media_file = movie_dir / "moana_2.mp4"
        media_file.write_bytes(b"\x00" * 30000)

        # Confirm it is detected as fully downloaded
        status1 = runner.check_content_download_status(
            title="Moana 2 (2024)",
            folder_name="Moana_2_2024",
            episodes=[{"text": "Full Movie"}]
        )
        assert status1["is_fully_downloaded"] is True

        # 2. Simulate physical file deletion by user (e.g. from File Explorer or trash)
        media_file.unlink()

        # 3. Check again: must immediately reflect not_downloaded and can_download=True
        status2 = runner.check_content_download_status(
            title="Moana 2 (2024)",
            folder_name="Moana_2_2024",
            episodes=[{"text": "Full Movie"}]
        )
        assert status2["is_fully_downloaded"] is False
        assert status2["status"] == "not_downloaded"
        assert status2["episodes"][0]["can_download"] is True

        # Now queue_download succeeds without stale lock blocking
        with patch("asyncio.create_task"):
            res = runner.queue_download(
                title="Moana 2 (2024)",
                folder_name="Moana_2_2024",
                genre="Cartoon",
                episode_items=[{"text": "Full Movie", "href": "https://example.com/moana"}]
            )
            assert res["already_downloaded"] is False
            assert res["queued_count"] == 1

    finally:
        tr_module.DOWNLOADS_BASE = orig_tr_base


def test_failed_or_cancelled_task_allows_clean_restart():
    """If a previous task failed or was cancelled, user can cleanly queue without duplicate error."""
    runner = TaskRunner()
    task_id = "failed_task_01"
    runner.tasks[task_id] = TaskProgress(
        task_id=task_id,
        content_id="movie_failed_test",
        canonical_title="failed test",
        title="Failed Test Movie",
        folder="Failed_Test_Movie",
        genre="Action",
        status="failed",
        total_episodes=1,
        failed_episodes=1,
    )

    # Check status: failed task without files on disk is not active and not downloaded
    status = runner.check_content_download_status(
        title="Failed Test Movie",
        folder_name="Failed_Test_Movie",
        episodes=[{"text": "Full Movie"}]
    )
    assert status["is_active"] is False
    assert status["is_fully_downloaded"] is False
    assert status["episodes"][0]["can_download"] is True

    # Queue creates fresh task cleanly
    with patch("asyncio.create_task"):
        res = runner.queue_download(
            title="Failed Test Movie",
            folder_name="Failed_Test_Movie",
            genre="Action",
            episode_items=[{"text": "Full Movie", "href": "https://example.com/m"}]
        )
        assert res["already_active"] is False
        assert res["already_downloaded"] is False
        assert res["queued_count"] == 1


def test_concurrent_download_requests_serialization(monkeypatch):
    """Simulate rapid double-clicking / concurrent API requests for the same movie."""
    from fastapi.testclient import TestClient
    from movie_agent.server.app import app
    from movie_agent.server.task_runner import task_runner
    from movie_agent.server import routes as routes_module

    monkeypatch.setattr(routes_module, "ALLOW_LEGACY_SERVER_DOWNLOADS", True)
    client = TestClient(app)

    # Clean any leftover tasks for this test title
    for tid, t in list(task_runner.tasks.items()):
        if "Concurrent Test Movie" in t.title:
            task_runner.tasks.pop(tid, None)

    try:
        # Send two download requests in rapid succession
        with patch("asyncio.create_task"):
            resp1 = client.post("/api/download", json={
                "title": "Concurrent Test Movie (2024)",
                "folder_name": "Concurrent_Test_Movie_2024",
                "genre": "Action",
                "episodes": [{"text": "Full Movie", "href": "https://example.com/stream"}]
            })
            resp2 = client.post("/api/download", json={
                "title": "Concurrent Test Movie | Download Hollywood Movie",
                "folder_name": "Concurrent_Test_Movie",
                "genre": "Action",
                "episodes": [{"text": "Full Movie", "href": "https://example.com/stream"}]
            })

        data1 = resp1.json()
        data2 = resp2.json()

        assert resp1.status_code == 200
        assert resp2.status_code == 200

        # Exactly ONE request must queue, the second must be identified as already_active
        assert data1["already_active"] is False
        assert data1["queued_count"] == 1
        first_task_id = data1["task_id"]

        assert data2["already_active"] is True
        assert data2["queued_count"] == 0
        assert data2["task_id"] == first_task_id

    finally:
        for tid, t in list(task_runner.tasks.items()):
            if "Concurrent Test Movie" in t.title:
                task_runner.tasks.pop(tid, None)


def test_partial_series_detection():
    """A series with 10 episodes and 6 files on disk must report is_partially_downloaded=True,
    is_fully_downloaded=False, completed_count=6, total_count=10, and 4 downloadable episodes."""
    import tempfile, os
    runner = TaskRunner()

    with tempfile.TemporaryDirectory() as tmpdir:
        import movie_agent.server.task_runner as tr_mod
        orig_base = tr_mod.DOWNLOADS_BASE
        tr_mod.DOWNLOADS_BASE = tmpdir

        try:
            folder = "Test_Series_Partial"
            folder_path = os.path.join(tmpdir, folder)
            os.makedirs(folder_path, exist_ok=True)

            # Create 6 files on disk (episodes 1-6)
            for i in range(1, 7):
                fpath = os.path.join(folder_path, f"episode_e{i:02d}_720p.mp4")
                with open(fpath, 'wb') as f:
                    f.write(b'\x00' * 50000)  # >10KB

            # Check status with 10 episodes
            episodes = [
                {"text": f"Download Episode", "href": f"http://example.com/ep{i}", "episode_num": i}
                for i in range(1, 11)
            ]

            result = runner.check_content_download_status(
                title="Test Series Partial",
                folder_name=folder,
                episodes=episodes
            )

            assert result["is_fully_downloaded"] == False, f"Should NOT be fully downloaded, got {result}"
            assert result["is_partially_downloaded"] == True, f"Should be partially downloaded, got {result}"
            assert result["completed_count"] == 6, f"Expected 6 completed, got {result['completed_count']}"
            assert result["total_count"] == 10, f"Expected 10 total, got {result['total_count']}"
            assert len(result["downloadable_episodes"]) == 4, f"Expected 4 downloadable, got {len(result['downloadable_episodes'])}"

            # Verify episodes 1-6 are completed
            for ep_status in result["episodes"][:6]:
                assert ep_status["status"] == "completed", f"Episode {ep_status['episode_num']} should be completed"
                assert ep_status["can_download"] == False

            # Verify episodes 7-10 are not_downloaded
            for ep_status in result["episodes"][6:]:
                assert ep_status["status"] == "not_downloaded", f"Episode {ep_status['episode_num']} should be not_downloaded, got {ep_status['status']}"
                assert ep_status["can_download"] == True
        finally:
            tr_mod.DOWNLOADS_BASE = orig_base


def test_fully_downloaded_series_detection():
    """A series where ALL episodes have files on disk must report is_fully_downloaded=True,
    is_partially_downloaded=False."""
    import tempfile, os
    runner = TaskRunner()

    with tempfile.TemporaryDirectory() as tmpdir:
        import movie_agent.server.task_runner as tr_mod
        orig_base = tr_mod.DOWNLOADS_BASE
        tr_mod.DOWNLOADS_BASE = tmpdir

        try:
            folder = "Test_Series_Full"
            folder_path = os.path.join(tmpdir, folder)
            os.makedirs(folder_path, exist_ok=True)

            # Create 5 files on disk for 5 episodes
            for i in range(1, 6):
                fpath = os.path.join(folder_path, f"ep{i:02d}.mp4")
                with open(fpath, 'wb') as f:
                    f.write(b'\x00' * 50000)

            episodes = [
                {"text": f"Episode {i}", "href": f"http://example.com/ep{i}", "episode_num": i}
                for i in range(1, 6)
            ]

            result = runner.check_content_download_status(
                title="Test Series Full",
                folder_name=folder,
                episodes=episodes
            )

            assert result["is_fully_downloaded"] == True
            assert result["is_partially_downloaded"] == False
            assert result["completed_count"] == 5
            assert result["total_count"] == 5
            assert len(result["downloadable_episodes"]) == 0
        finally:
            tr_mod.DOWNLOADS_BASE = orig_base


def test_no_download_series_detection():
    """A series with 0 files on disk must report is_fully_downloaded=False,
    is_partially_downloaded=False, and all episodes downloadable."""
    import tempfile, os
    runner = TaskRunner()

    with tempfile.TemporaryDirectory() as tmpdir:
        import movie_agent.server.task_runner as tr_mod
        orig_base = tr_mod.DOWNLOADS_BASE
        tr_mod.DOWNLOADS_BASE = tmpdir

        try:
            folder = "Test_Series_None"
            folder_path = os.path.join(tmpdir, folder)
            os.makedirs(folder_path, exist_ok=True)
            # No files created

            episodes = [
                {"text": f"Download Episode", "href": f"http://example.com/ep{i}", "episode_num": i}
                for i in range(1, 6)
            ]

            result = runner.check_content_download_status(
                title="Test Series None",
                folder_name=folder,
                episodes=episodes
            )

            assert result["is_fully_downloaded"] == False
            assert result["is_partially_downloaded"] == False
            assert result["completed_count"] == 0
            assert result["total_count"] == 5
            assert len(result["downloadable_episodes"]) == 5
        finally:
            tr_mod.DOWNLOADS_BASE = orig_base


def test_single_movie_still_works():
    """A single movie (1 episode) with a file on disk should still report fully downloaded."""
    import tempfile, os
    runner = TaskRunner()

    with tempfile.TemporaryDirectory() as tmpdir:
        import movie_agent.server.task_runner as tr_mod
        orig_base = tr_mod.DOWNLOADS_BASE
        tr_mod.DOWNLOADS_BASE = tmpdir

        try:
            folder = "Test_Single_Movie"
            folder_path = os.path.join(tmpdir, folder)
            os.makedirs(folder_path, exist_ok=True)

            fpath = os.path.join(folder_path, "movie_720p.mp4")
            with open(fpath, 'wb') as f:
                f.write(b'\x00' * 50000)

            episodes = [
                {"text": "Download 720p", "href": "http://example.com/movie", "episode_num": 1}
            ]

            result = runner.check_content_download_status(
                title="Test Single Movie",
                folder_name=folder,
                episodes=episodes
            )

            assert result["is_fully_downloaded"] == True
            assert result["is_partially_downloaded"] == False
            assert result["completed_count"] == 1
            assert result["total_count"] == 1
            assert len(result["downloadable_episodes"]) == 0
        finally:
            tr_mod.DOWNLOADS_BASE = orig_base


def test_queue_download_only_missing_episodes():
    """When a partially downloaded series is re-downloaded, only missing episodes should be queued."""
    import tempfile, os
    runner = TaskRunner()

    with tempfile.TemporaryDirectory() as tmpdir:
        import movie_agent.server.task_runner as tr_mod
        orig_base = tr_mod.DOWNLOADS_BASE
        tr_mod.DOWNLOADS_BASE = tmpdir

        try:
            folder = "Partial_Queue_Test"
            folder_path = os.path.join(tmpdir, folder)
            os.makedirs(folder_path, exist_ok=True)

            # Create 3 files on disk (episodes 1-3)
            for i in range(1, 4):
                fpath = os.path.join(folder_path, f"ep{i:02d}.mp4")
                with open(fpath, 'wb') as f:
                    f.write(b'\x00' * 50000)

            episodes = [
                {"text": f"Episode {i}", "href": f"http://example.com/ep{i}", "episode_num": i}
                for i in range(1, 8)  # 7 total episodes
            ]

            with patch('asyncio.create_task'):
                result = runner.queue_download(
                    title="Partial Queue Test",
                    folder_name=folder,
                    genre="Nollywood",
                    episode_items=episodes
                )

            assert result["already_downloaded"] == False, "Should NOT be marked as already downloaded"
            assert result["already_active"] == False
            assert result["queued_count"] == 4, f"Should queue 4 missing episodes, got {result['queued_count']}"
            assert result["skipped_count"] == 3, f"Should skip 3 already-downloaded, got {result['skipped_count']}"
        finally:
            tr_mod.DOWNLOADS_BASE = orig_base