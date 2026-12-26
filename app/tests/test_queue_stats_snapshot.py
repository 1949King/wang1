"""任务中心轮询与任务表写入交错时，不能把两个时间点的数字混在一起。"""
import threading
import unittest
from unittest.mock import patch

from app.core import canvas_gen_jobs as jobs


class QueueStatsSnapshotTest(unittest.TestCase):
    def test_submit_and_prune_at_unlock_do_not_change_snapshot(self):
        rows = {
            'a': {'kind': 'image', 'status': jobs.ST_RUNNING},
            'b': {'kind': 'image', 'status': jobs.ST_CANCELLING},
            'c': {'kind': 'video', 'status': jobs.ST_QUEUED},
            'd': {'kind': 'video', 'status': jobs.ST_DONE},
        }
        stats = {'submitted': 4, 'done': 1}

        class InterleavingLock:
            lock = threading.RLock()

            def __enter__(self):
                self.lock.acquire()

            def __exit__(self, *args):
                self.lock.release()
                # 确定性模拟竞争线程在首次解锁后立即推进任务、裁剪旧项、提交新项。
                if 'd' in rows:
                    rows['c']['status'] = jobs.ST_RUNNING
                    del rows['d']
                    rows['e'] = {'kind': 'audio', 'status': jobs.ST_QUEUED}
                    stats['submitted'] += 1

        with patch.multiple(jobs, _JOBS=rows, _STATS=stats, _JOBS_LOCK=InterleavingLock()):
            first = jobs.queue_stats()
            second = jobs.queue_stats()
        self.assertEqual((first['submitted'], first['retained'], first['running'], first['queued']), (4, 4, 2, 1))
        self.assertEqual(first['kinds'], {'image': {'queued': 0, 'running': 2}, 'video': {'queued': 1, 'running': 0}})
        self.assertEqual(second['submitted'], 5)
        self.assertEqual(second['running'], 3)
        self.assertEqual(second['kinds']['audio']['queued'], 1)
