from starlette.testclient import TestClient


class LocalClient(TestClient):
    """Asks for the address a browser would use. The default host, "testserver", is refused."""

    __test__ = False  # For pytest, which would take the inherited name for a test.

    def __init__(self, app):
        super().__init__(app, base_url="http://127.0.0.1:8088")
