import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from lib.auth import check_auth, require_admin
from lib.helpers import BaseHandler
from lib.db import (ensure_cabinets_schema, ensure_wines_columns, list_cabinets, create_cabinets,
                    rename_cabinet, reorder_cabinets, delete_cabinet, resolve_owner_id)
from urllib.parse import urlparse, parse_qs


class handler(BaseHandler):
    def do_GET(self):
        auth = check_auth(self)
        if not auth: return
        username, role = auth
        ensure_cabinets_schema()
        parsed = urlparse(self.path)
        requested_owner = parse_qs(parsed.query).get("owner", [None])[0]
        owner_id = resolve_owner_id(username, role, requested_owner)
        self.json_response(200, {"cabinets": list_cabinets(owner_id)})

    def do_POST(self):
        auth = require_admin(self)
        if not auth: return
        username, role = auth
        ensure_cabinets_schema()
        owner_id = resolve_owner_id(username, role)
        try:
            data = self.read_json()
            names = [str(n).strip() for n in (data.get("names") or []) if str(n).strip()]
            if not names:
                self.json_response(400, {"message": "Minimaal 1 wijnkastnaam is vereist."})
                return
            if len(names) > 50:
                self.json_response(400, {"message": "Maximaal 50 wijnkasten."})
                return
            cabinets = create_cabinets(owner_id, names)
            self.json_response(201, {"cabinets": cabinets})
        except Exception as e:
            self.json_response(400, {"message": str(e)})

    def do_PATCH(self):
        """{id, name} hernoemt een kast (en past de wijnen aan); {order: [id, …]} zet de volgorde."""
        auth = require_admin(self)
        if not auth: return
        username, role = auth
        ensure_cabinets_schema()
        ensure_wines_columns()
        owner_id = resolve_owner_id(username, role)
        try:
            data = self.read_json()
            if "order" in data:
                cabinets = reorder_cabinets(owner_id, data.get("order") or [])
            else:
                cabinets = rename_cabinet(owner_id, int(data.get("id") or 0), data.get("name"))
            self.json_response(200, {"cabinets": cabinets})
        except LookupError as e:
            self.json_response(404, {"message": str(e)})
        except Exception as e:
            self.json_response(400, {"message": str(e)})

    def do_DELETE(self):
        """?id=<kast>[&moveTo=<kastnaam>] — met flessen erin is moveTo verplicht (leeg = niet ingedeeld)."""
        auth = require_admin(self)
        if not auth: return
        username, role = auth
        ensure_cabinets_schema()
        ensure_wines_columns()
        owner_id = resolve_owner_id(username, role)
        params = parse_qs(urlparse(self.path).query, keep_blank_values=True)
        try:
            cab_id = int((params.get("id", ["0"])[0]) or 0)
            move_to = params["moveTo"][0] if "moveTo" in params else False
            cabinets = delete_cabinet(owner_id, cab_id, move_to)
            self.json_response(200, {"cabinets": cabinets})
        except PermissionError as e:
            usage = e.args[0] if e.args else {}
            self.json_response(409, {"message": "Er liggen nog flessen in deze kast.", "usage": usage})
        except LookupError as e:
            self.json_response(404, {"message": str(e)})
        except Exception as e:
            self.json_response(400, {"message": str(e)})
