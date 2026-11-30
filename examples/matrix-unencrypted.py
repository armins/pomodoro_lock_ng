#!/usr/bin/python3
import json
import sys
from http.client import HTTPSConnection
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

settings = json.loads(
    Path(__file__).with_name("matrix.json").read_text(encoding="utf-8")
)
room = quote(settings["room_id"], safe="")
connection = HTTPSConnection(settings["server"], timeout=10)
connection.request(
    "PUT",
    f"/_matrix/client/v3/rooms/{room}/send/m.room.message/{uuid4()}",
    body=json.dumps({"msgtype": "m.text", "body": sys.argv[1]}),
    headers={
        "Authorization": f"Bearer {settings['access_token']}",
        "Content-Type": "application/json",
    },
)
response = connection.getresponse()
connection.close()
if response.status != 200:
    sys.exit(f"Matrix returned HTTP {response.status}")
