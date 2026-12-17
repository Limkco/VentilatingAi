import json
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from ventilating_ai.dashboard import start_dashboard


class LocalDashboardTests(unittest.TestCase):
    def test_dashboard_is_loopback_only_and_serves_read_only_stats(self):
        server=start_dashboard(0,lambda:{"worker_id":"worker-test","online":True,"points_earned":3})
        try:
            self.assertEqual(server.server_address[0],"127.0.0.1")
            base=f"http://127.0.0.1:{server.server_port}"
            with urlopen(base+"/") as response:
                page=response.read().decode()
                self.assertEqual(response.status,200)
                self.assertIn("节点贡献面板",page)
            with urlopen(base+"/api/stats") as response:
                stats=json.loads(response.read())
                self.assertEqual(stats["points_earned"],3)
                self.assertEqual(response.headers["Cache-Control"],"no-store")
            request=Request(base+"/api/stats",headers={"Host":"evil.example"})
            with self.assertRaises(HTTPError) as caught:
                urlopen(request)
            self.assertEqual(caught.exception.code,403)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
