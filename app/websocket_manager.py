from collections import defaultdict
from fastapi import WebSocket


class ConnectionManager:
    def __init__(self):
        self.connections: dict[str, set[WebSocket]] = defaultdict(set)

    async def connect(self, incident_id: str, websocket: WebSocket):
        await websocket.accept(subprotocol="goldenlink" if "goldenlink" in websocket.scope.get("subprotocols",[]) else None)
        self.connections[incident_id].add(websocket)

    def disconnect(self, incident_id: str, websocket: WebSocket):
        self.connections[incident_id].discard(websocket)
        if not self.connections[incident_id]:
            self.connections.pop(incident_id, None)

    async def broadcast(self, incident_id: str, message: dict):
        dead = []
        for websocket in list(self.connections.get(incident_id, set())):
            try:
                await websocket.send_json(message)
            except Exception:
                dead.append(websocket)
        for websocket in dead:
            self.disconnect(incident_id, websocket)


manager = ConnectionManager()
