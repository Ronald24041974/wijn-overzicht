import json
import os
import psycopg2
import psycopg2.extras
import time


# ── Users table ────────────────────────────────────────────────────────────────

def ensure_users_schema():
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id            SERIAL PRIMARY KEY,
                    username      TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    role          TEXT NOT NULL DEFAULT 'readonly',
                    created_at    BIGINT DEFAULT 0,
                    totp_secret   TEXT
                )
            """)
            cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS created_at BIGINT DEFAULT 0")
            cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_secret TEXT")
            cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS owner_id INTEGER REFERENCES users(id)")
        conn.commit()


def get_user(username: str):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, password_hash, role, owner_id FROM users WHERE username=%s",
                (username,)
            )
            return cur.fetchone()


def list_users():
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, username, role, totp_secret, owner_id FROM users ORDER BY id")
            rows = cur.fetchall()
    return [
        {"id": r["id"], "username": r["username"], "role": r["role"],
         "totpEnabled": bool(r.get("totp_secret")), "sharesOwnerId": r.get("owner_id")}
        for r in rows
    ]


def create_user(username: str, password_hash: str, role: str, owner_id: int = None):
    now = int(time.time())
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users (username, password_hash, role, created_at, owner_id) VALUES (%s, %s, %s, %s, %s)",
                (username, password_hash, role, now, owner_id)
            )
        conn.commit()


def delete_user(username: str):
    """Verwijdert de gebruiker mét zijn/haar wijnen en kasten (owner_id-koppeling).
    Lezers die deze kelder deelden (users.owner_id) vallen terug op hun eigen,
    lege kelder i.p.v. mee te crashen op de foreign key."""
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE username=%s", (username,))
            row = cur.fetchone()
            if not row:
                return
            uid = row["id"]
            cur.execute("UPDATE users SET owner_id=NULL WHERE owner_id=%s", (uid,))
            cur.execute("DELETE FROM wines WHERE owner_id=%s", (uid,))
            cur.execute("DELETE FROM cabinets WHERE owner_id=%s", (uid,))
            cur.execute("DELETE FROM users WHERE id=%s", (uid,))
        conn.commit()


def update_password(username: str, password_hash: str):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE users SET password_hash=%s WHERE username=%s",
                (password_hash, username)
            )
        conn.commit()


def count_users() -> int:
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM users")
            return cur.fetchone()["c"]


def count_superadmins() -> int:
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM users WHERE role='superadmin'")
            return cur.fetchone()["c"]


def get_totp_secret(username: str):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT totp_secret FROM users WHERE username=%s", (username,))
            row = cur.fetchone()
    return row["totp_secret"] if row else None


def set_totp_secret(username: str, secret):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE users SET totp_secret=%s WHERE username=%s", (secret, username))
        conn.commit()


def get_wine_owner(wine_id) -> int | None:
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT owner_id FROM wines WHERE id=%s", (wine_id,))
            row = cur.fetchone()
    return row["owner_id"] if row else None


def resolve_owner_id(username: str, role: str, requested_owner=None, user=None) -> int:
    """Eigen user-id, tenzij:
    - superadmin een andere owner opvraagt (alleen voor leesdoeleinden), of
    - de gebruiker een 'lezer' is die gekoppeld is aan iemand anders' kelder (owner_id op users)."""
    if user is None:
        user = get_user(username)
    own_id = user["id"] if user else None
    if role == "superadmin" and requested_owner not in (None, ""):
        try:
            return int(requested_owner)
        except (TypeError, ValueError):
            return own_id
    if role == "readonly" and user and user.get("owner_id"):
        return user["owner_id"]
    return own_id


def get_db():
    conn = psycopg2.connect(os.environ["DATABASE_URL"])
    conn.cursor_factory = psycopg2.extras.RealDictCursor
    return conn


def ensure_wines_columns():
    """Idempotente kolom-toevoeging, los van ensure_schema() (die niet in productie draait)."""
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("ALTER TABLE wines ADD COLUMN IF NOT EXISTS proposed_at BIGINT DEFAULT 0")
            cur.execute("ALTER TABLE wines ADD COLUMN IF NOT EXISTS owner_id INTEGER REFERENCES users(id)")
            cur.execute("ALTER TABLE wines ADD COLUMN IF NOT EXISTS producer TEXT")
            cur.execute("ALTER TABLE wines ADD COLUMN IF NOT EXISTS alcohol REAL")
            cur.execute("ALTER TABLE wines ADD COLUMN IF NOT EXISTS vivino_wine_id INTEGER")
            cur.execute("ALTER TABLE wines ADD COLUMN IF NOT EXISTS vivino_vintage_id INTEGER")
            cur.execute("ALTER TABLE wines ADD COLUMN IF NOT EXISTS vivino_ratings_count INTEGER")
            cur.execute("ALTER TABLE wines ADD COLUMN IF NOT EXISTS drink_from INTEGER")
            cur.execute("ALTER TABLE wines ADD COLUMN IF NOT EXISTS drink_to INTEGER")
            cur.execute("ALTER TABLE wines ADD COLUMN IF NOT EXISTS drink_confirmed BOOLEAN DEFAULT FALSE")
            cur.execute("ALTER TABLE wines ADD COLUMN IF NOT EXISTS drink_reason TEXT")
            cur.execute("ALTER TABLE wines ADD COLUMN IF NOT EXISTS pairings JSONB DEFAULT '[]'::jsonb")
            cur.execute("ALTER TABLE wines ADD COLUMN IF NOT EXISTS supplierurl TEXT")
            # Verdeling over wijnkasten: [{"cabinet": "Wijnkast 1" | null, "qty": 2}, ...]
            cur.execute("ALTER TABLE wines ADD COLUMN IF NOT EXISTS placements JSONB")
        conn.commit()


def ensure_cabinets_schema():
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS cabinets (
                    id          SERIAL PRIMARY KEY,
                    owner_id    INTEGER REFERENCES users(id),
                    name        TEXT NOT NULL,
                    sort_order  INTEGER DEFAULT 0,
                    created_at  BIGINT DEFAULT 0
                )
            """)
        conn.commit()


def list_cabinets(owner_id: int) -> list:
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, name, sort_order FROM cabinets WHERE owner_id=%s ORDER BY sort_order, id",
                (owner_id,)
            )
            rows = cur.fetchall()
    return [{"id": r["id"], "name": r["name"]} for r in rows]


RESERVED_CABINET = "Niet ingedeeld"


def _validate_cabinet_name(name: str, existing: list) -> str:
    name = (name or "").strip()
    if not name:
        raise ValueError("Geef de wijnkast een naam.")
    if len(name) > 60:
        raise ValueError("Naam is te lang (maximaal 60 tekens).")
    if name.lower() == RESERVED_CABINET.lower():
        raise ValueError(f"'{RESERVED_CABINET}' is een gereserveerde naam.")
    if name.lower() in {e.lower() for e in existing}:
        raise ValueError(f"Er bestaat al een wijnkast met de naam '{name}'.")
    return name


def create_cabinets(owner_id: int, names: list) -> list:
    """Voegt kasten toe achteraan; namen moeten uniek zijn (hoofdletterongevoelig)."""
    now = int(time.time())
    current = list_cabinets(owner_id)
    taken = [c["name"] for c in current]
    clean = []
    for n in names:
        v = _validate_cabinet_name(n, taken + clean)
        clean.append(v)
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(sort_order), -1) AS m FROM cabinets WHERE owner_id=%s", (owner_id,))
            start = cur.fetchone()["m"] + 1
            for i, name in enumerate(clean):
                cur.execute(
                    "INSERT INTO cabinets (owner_id, name, sort_order, created_at) VALUES (%s,%s,%s,%s)",
                    (owner_id, name, start + i, now)
                )
        conn.commit()
    return list_cabinets(owner_id)


def _remap_cabinet(cur, owner_id: int, old: str, new):
    """Zet in alle wijnen van deze eigenaar kast `old` om naar `new` (None = niet ingedeeld).
    Plaatsingen die daardoor in dezelfde kast komen, worden samengevoegd."""
    cur.execute("SELECT id, quantity, cabinet, placements FROM wines WHERE owner_id=%s", (owner_id,))
    for r in cur.fetchall():
        pl = effective_placements(r["placements"], r["cabinet"], r["quantity"])
        if r["cabinet"] != old and not any(p["cabinet"] == old for p in pl):
            continue
        pl2 = clean_placements([
            {"cabinet": new if p["cabinet"] == old else p["cabinet"], "qty": p["qty"]} for p in pl
        ])
        cab = new if r["cabinet"] == old else r["cabinet"]
        cab = primary_cabinet(pl2, cab)
        cur.execute(
            "UPDATE wines SET cabinet=%s, placements=%s::jsonb WHERE id=%s AND owner_id=%s",
            (cab, json.dumps(pl2), r["id"], owner_id),
        )


def cabinet_usage(owner_id: int, name: str) -> dict:
    """Hoeveel wijnen/flessen liggen er in deze kast?"""
    wines = bottles = 0
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT quantity, cabinet, placements FROM wines WHERE owner_id=%s", (owner_id,))
            for r in cur.fetchall():
                n = sum(p["qty"] for p in effective_placements(r["placements"], r["cabinet"], r["quantity"]) if p["cabinet"] == name)
                if n:
                    wines += 1
                    bottles += n
    return {"wines": wines, "bottles": bottles}


def rename_cabinet(owner_id: int, cab_id: int, new_name: str) -> list:
    cabs = list_cabinets(owner_id)
    cur_cab = next((c for c in cabs if c["id"] == cab_id), None)
    if not cur_cab:
        raise LookupError("Wijnkast niet gevonden.")
    new_name = _validate_cabinet_name(new_name, [c["name"] for c in cabs if c["id"] != cab_id])
    if new_name != cur_cab["name"]:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE cabinets SET name=%s WHERE id=%s AND owner_id=%s", (new_name, cab_id, owner_id))
                _remap_cabinet(cur, owner_id, cur_cab["name"], new_name)
            conn.commit()
    return list_cabinets(owner_id)


def reorder_cabinets(owner_id: int, ids: list) -> list:
    own = {c["id"] for c in list_cabinets(owner_id)}
    ids = [int(i) for i in ids]
    if set(ids) != own or len(ids) != len(own):
        raise ValueError("Ongeldige volgorde.")
    with get_db() as conn:
        with conn.cursor() as cur:
            for i, cid in enumerate(ids):
                cur.execute("UPDATE cabinets SET sort_order=%s WHERE id=%s AND owner_id=%s", (i, cid, owner_id))
        conn.commit()
    return list_cabinets(owner_id)


def delete_cabinet(owner_id: int, cab_id: int, move_to=False) -> list:
    """Verwijdert een kast. Liggen er flessen in, dan is `move_to` verplicht:
    een kastnaam, of None/'' voor 'niet ingedeeld'. move_to=False betekent: niet opgegeven."""
    cabs = list_cabinets(owner_id)
    cab = next((c for c in cabs if c["id"] == cab_id), None)
    if not cab:
        raise LookupError("Wijnkast niet gevonden.")
    usage = cabinet_usage(owner_id, cab["name"])
    target = None
    if move_to is not False:
        target = (move_to or "").strip() or None
        if target == RESERVED_CABINET:
            target = None
        if target is not None and target == cab["name"]:
            raise ValueError("Kies een andere kast om de flessen naartoe te verplaatsen.")
        if target is not None and target not in {c["name"] for c in cabs}:
            raise ValueError("Doelkast bestaat niet.")
    elif usage["bottles"] > 0:
        raise PermissionError(usage)
    with get_db() as conn:
        with conn.cursor() as cur:
            _remap_cabinet(cur, owner_id, cab["name"], target)
            cur.execute("DELETE FROM cabinets WHERE id=%s AND owner_id=%s", (cab_id, owner_id))
        conn.commit()
    return list_cabinets(owner_id)


def ensure_schema():
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS wines (
                    id              SERIAL PRIMARY KEY,
                    name            TEXT,
                    type            TEXT,
                    grape           TEXT,
                    country         TEXT,
                    region          TEXT,
                    year            INTEGER,
                    quantity        INTEGER,
                    vivino          REAL,
                    purchaseprice   REAL,
                    purchasevalue   REAL,
                    currentprice    REAL,
                    currentvalue    REAL,
                    note            TEXT,
                    cabinet         TEXT,
                    score           INTEGER,
                    suppliername    TEXT,
                    suppliercontact TEXT,
                    supplieraddress TEXT,
                    supplierphone   TEXT,
                    supplieremail   TEXT,
                    suckling        REAL,
                    updatedat       BIGINT DEFAULT 0,
                    image_data      BYTEA,
                    thumb_data      BYTEA,
                    proposed_data   BYTEA,
                    proposed_at     BIGINT DEFAULT 0
                )
            """)
        conn.commit()


WINE_COLS = (
    "id,name,type,grape,country,region,year,quantity,vivino,"
    "purchaseprice,purchasevalue,currentprice,currentvalue,note,cabinet,"
    "score,suppliername,suppliercontact,supplieraddress,supplierphone,"
    "supplieremail,suckling,updatedat,producer,alcohol,"
    "vivino_wine_id,vivino_vintage_id,vivino_ratings_count,"
    "drink_from,drink_to,drink_confirmed,drink_reason,pairings,supplierurl,placements"
)


# ── Plaatsingen: één wijn kan over meerdere wijnkasten verdeeld liggen ─────────
# `quantity` blijft het totaal; `placements` verdeelt dat totaal over kasten
# (cabinet None = niet ingedeeld). `cabinet` blijft bestaan als "hoofdkast"
# (kast met de meeste flessen) voor oudere code en zoekopdrachten.

def clean_placements(raw) -> list:
    """Normaliseert invoer: lege namen -> None, dubbele kasten samenvoegen, qty<=0 weglaten."""
    merged = {}
    for p in (raw or []):
        if not isinstance(p, dict):
            continue
        name = (p.get("cabinet") or "").strip() or None
        if name == "Niet ingedeeld":
            name = None
        qty = number_or_none(p.get("qty"), integer=True) or 0
        if qty > 0:
            merged[name] = merged.get(name, 0) + qty
    return [{"cabinet": k, "qty": v} for k, v in merged.items()]


def effective_placements(placements, cabinet, quantity) -> list:
    """Opgeslagen plaatsingen, of (oudere wijnen) alles in de ene `cabinet`."""
    pl = clean_placements(placements if isinstance(placements, list) else [])
    if pl:
        return pl
    qty = quantity or 0
    return [{"cabinet": cabinet or None, "qty": qty}] if qty > 0 else []


def primary_cabinet(placements: list, fallback=None):
    if not placements:
        return fallback
    best = max(placements, key=lambda p: p["qty"])  # bij gelijk: eerste
    return best["cabinet"]


def reconcile_placements(placements: list, new_qty: int, default_cabinet=None) -> list:
    """Past een totaalwijziging toe zonder dat de client een verdeling meestuurt:
    erbij -> eerste plaatsing (of default_cabinet), eraf -> uit de kast met de meeste flessen."""
    pl = [dict(p) for p in placements]
    diff = new_qty - sum(p["qty"] for p in pl)
    if diff > 0:
        if pl:
            pl[0]["qty"] += diff
        else:
            pl = [{"cabinet": default_cabinet or None, "qty": diff}]
    elif diff < 0:
        left = -diff
        while left > 0 and pl:
            i = max(range(len(pl)), key=lambda j: pl[j]["qty"])
            take = min(left, pl[i]["qty"])
            pl[i]["qty"] -= take
            left -= take
            if pl[i]["qty"] <= 0:
                pl.pop(i)
    return pl


def serialize_wine(row):
    r = dict(row)
    return {
        "id":              f"wine-{r['id']}",
        "rowNumber":       r["id"],
        "name":            r["name"],
        "type":            r["type"],
        "grape":           r["grape"],
        "country":         r["country"],
        "region":          r["region"],
        "year":            r["year"],
        "quantity":        r["quantity"],
        "vivino":          r["vivino"],
        "purchasePrice":   r["purchaseprice"],
        "purchaseValue":   r["purchasevalue"],
        "currentPrice":    r["currentprice"],
        "currentValue":    r["currentvalue"],
        "note":            r["note"],
        "cabinet":         r["cabinet"],
        "score":           r["score"],
        "supplierName":    r["suppliername"],
        "supplierContact": r["suppliercontact"],
        "supplierAddress": r["supplieraddress"],
        "supplierPhone":   r["supplierphone"],
        "supplierEmail":   r["supplieremail"],
        "supplierUrl":     r.get("supplierurl"),
        "suckling":        r["suckling"],
        "updatedAt":       r["updatedat"],
        "producer":        r.get("producer"),
        "alcohol":         r.get("alcohol"),
        "vivinoWineId":    r.get("vivino_wine_id"),
        "vivinoVintageId": r.get("vivino_vintage_id"),
        "vivinoRatingsCount": r.get("vivino_ratings_count"),
        "drinkFrom":       r.get("drink_from"),
        "drinkTo":         r.get("drink_to"),
        "drinkConfirmed":  bool(r.get("drink_confirmed")),
        "drinkReason":     r.get("drink_reason"),
        "pairings":        r.get("pairings") or [],
        "placements":      effective_placements(r.get("placements"), r.get("cabinet"), r.get("quantity")),
    }


def load_wines(owner_id: int):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT " + WINE_COLS + " "
                "FROM wines WHERE owner_id=%s AND name IS NOT NULL AND name != '' ORDER BY id",
                (owner_id,)
            )
            rows = cur.fetchall()
    return [serialize_wine(r) for r in rows]


def number_or_none(value, integer=False):
    if value is None or value == "":
        return None
    try:
        return int(value) if integer else float(value)
    except (ValueError, TypeError):
        return None


def add_wine(data: dict, owner_id: int) -> dict:
    qty = number_or_none(data.get("quantity"), integer=True) or 0
    pp  = number_or_none(data.get("purchasePrice")) or 0
    cp  = number_or_none(data.get("currentPrice")) or 0
    now = int(time.time())
    if "placements" in data:
        pl = clean_placements(data.get("placements"))
        qty = sum(p["qty"] for p in pl)
    else:
        pl = reconcile_placements([], qty, data.get("cabinet") or None)
    cabinet = primary_cabinet(pl, data.get("cabinet") or None)
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO wines (name,type,grape,country,region,year,quantity,
                    vivino,purchaseprice,purchasevalue,currentprice,currentvalue,
                    note,cabinet,score,suppliername,suppliercontact,supplieraddress,
                    supplierphone,supplieremail,suckling,updatedat,owner_id,producer,alcohol,
                    drink_from,drink_to,drink_confirmed,placements)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                RETURNING id
            """, (
                data.get("name") or None,
                data.get("type") or None,
                data.get("grape") or None,
                data.get("country") or None,
                data.get("region") or None,
                number_or_none(data.get("year"), integer=True),
                qty,
                number_or_none(data.get("vivino")),
                pp or None,
                qty * pp if pp else None,
                cp or None,
                qty * cp if cp else None,
                data.get("note") or None,
                cabinet,
                number_or_none(data.get("score"), integer=True),
                data.get("supplierName") or None,
                data.get("supplierContact") or None,
                data.get("supplierAddress") or None,
                data.get("supplierPhone") or None,
                data.get("supplierEmail") or None,
                number_or_none(data.get("suckling")),
                now,
                owner_id,
                data.get("producer") or None,
                number_or_none(data.get("alcohol")),
                number_or_none(data.get("drinkFrom"), integer=True),
                number_or_none(data.get("drinkTo"), integer=True),
                bool(data.get("drinkConfirmed")) if data.get("drinkFrom") or data.get("drinkTo") else False,
                json.dumps(pl),
            ))
            wine_id = cur.fetchone()["id"]
        conn.commit()
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT " + WINE_COLS + " FROM wines WHERE id=%s", (wine_id,)
            )
            row = cur.fetchone()
    return serialize_wine(row)


def update_wine(data: dict, owner_id: int) -> dict:
    wine_id = int(data.get("rowNumber") or 0)
    if not wine_id:
        raise ValueError("Ongeldig wine ID")
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT " + WINE_COLS + " FROM wines WHERE id=%s AND owner_id=%s",
                (wine_id, owner_id)
            )
            existing = cur.fetchone()
    if not existing:
        raise ValueError(f"Wijn ID {wine_id} niet gevonden")
    ex = dict(existing)

    def _pick(key, db_key=None):
        db = db_key or key.lower()
        return (data[key] or None) if key in data else ex.get(db)

    qty = number_or_none(data.get("quantity"), integer=True) if "quantity" in data else (ex.get("quantity") or 0)
    qty = qty or 0

    # Verdeling over kasten. De client mag `placements` meesturen (dan bepaalt de som het totaal);
    # anders blijft de bestaande verdeling staan en wordt een totaalwijziging daarop toegepast.
    ex_cabinet = ex.get("cabinet")
    ex_pl = effective_placements(ex.get("placements"), ex_cabinet, ex.get("quantity"))
    if "placements" in data:
        pl = clean_placements(data.get("placements"))
        qty = sum(p["qty"] for p in pl)
    else:
        pl = reconcile_placements(ex_pl, qty, ex_cabinet)
        # Oudere clients sturen één `cabinet`: verplaats alleen als er niet over meerdere kasten verdeeld is
        if "cabinet" in data and len(pl) == 1:
            new_cab = (data.get("cabinet") or None)
            if new_cab == "Niet ingedeeld":
                new_cab = None
            if new_cab != pl[0]["cabinet"] and new_cab != ex_cabinet:
                pl[0]["cabinet"] = new_cab
    cabinet_value = primary_cabinet(pl, (data.get("cabinet") or None) if "cabinet" in data and not pl else ex_cabinet)
    pp  = number_or_none(data.get("purchasePrice")) if "purchasePrice" in data else ex.get("purchaseprice")
    cp  = number_or_none(data.get("currentPrice"))  if "currentPrice"  in data else ex.get("currentprice")
    quantity_only = set(data.keys()) <= {"rowNumber", "quantity"}
    now = ex.get("updatedat") if quantity_only else int(time.time())

    drink_from = number_or_none(data.get("drinkFrom"), integer=True) if "drinkFrom" in data else ex.get("drink_from")
    drink_to   = number_or_none(data.get("drinkTo"), integer=True)   if "drinkTo" in data   else ex.get("drink_to")
    if drink_from and drink_to and drink_to < drink_from:
        raise ValueError("Drinkvenster: 'tot' ligt vóór 'van'")
    # De klassieke app stuurt bij elke save álle velden mee, dus kijk naar echte wijzigingen
    window_changed = drink_from != ex.get("drink_from") or drink_to != ex.get("drink_to")
    if "drinkConfirmed" in data:
        drink_confirmed = bool(data["drinkConfirmed"])
    elif window_changed:
        # Handmatig ingevulde jaren gelden als bevestigd door de gebruiker
        drink_confirmed = True
    else:
        drink_confirmed = bool(ex.get("drink_confirmed"))
    if not (drink_from or drink_to):
        drink_confirmed = False
    # Bij een handmatige wijziging vervalt de motivatie van de schatting
    drink_reason = None if window_changed else ex.get("drink_reason")

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE wines SET
                    name=%s,type=%s,grape=%s,country=%s,region=%s,year=%s,quantity=%s,
                    vivino=%s,purchaseprice=%s,purchasevalue=%s,currentprice=%s,currentvalue=%s,
                    note=%s,cabinet=%s,score=%s,suppliername=%s,suppliercontact=%s,
                    supplieraddress=%s,supplierphone=%s,supplieremail=%s,suckling=%s,updatedat=%s,
                    producer=%s,alcohol=%s,drink_from=%s,drink_to=%s,drink_confirmed=%s,drink_reason=%s,
                    supplierurl=%s,placements=%s::jsonb
                WHERE id=%s AND owner_id=%s
            """, (
                _pick("name"),
                _pick("type"),
                _pick("grape"),
                _pick("country"),
                _pick("region"),
                number_or_none(data.get("year"), integer=True) if "year" in data else ex.get("year"),
                qty,
                number_or_none(data.get("vivino")) if "vivino" in data else ex.get("vivino"),
                pp,
                (qty * pp) if (pp and qty) else None,
                cp,
                (qty * cp) if (cp and qty) else None,
                _pick("note"),
                cabinet_value,
                number_or_none(data.get("score"), integer=True) if "score" in data else ex.get("score"),
                _pick("supplierName", "suppliername"),
                _pick("supplierContact", "suppliercontact"),
                _pick("supplierAddress", "supplieraddress"),
                _pick("supplierPhone", "supplierphone"),
                _pick("supplierEmail", "supplieremail"),
                number_or_none(data.get("suckling")) if "suckling" in data else ex.get("suckling"),
                now,
                _pick("producer"),
                number_or_none(data.get("alcohol")) if "alcohol" in data else ex.get("alcohol"),
                drink_from,
                drink_to,
                drink_confirmed,
                drink_reason,
                _pick("supplierUrl", "supplierurl"),
                json.dumps(pl),
                wine_id,
                owner_id,
            ))
        conn.commit()
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT " + WINE_COLS + " FROM wines WHERE id=%s", (wine_id,)
            )
            row = cur.fetchone()
    return serialize_wine(row)


def get_wine_row(wine_id: int, owner_id: int):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT " + WINE_COLS + " FROM wines WHERE id=%s AND owner_id=%s", (wine_id, owner_id))
            row = cur.fetchone()
    return serialize_wine(row) if row else None


def apply_vivino_match(wine_id: int, owner_id: int, c: dict) -> dict:
    """Schrijft een door de gebruiker bevestigde Vivino-kandidaat weg.
    Regio/land worden alleen ingevuld als ze bij ons nog leeg zijn."""
    rating = number_or_none(c.get("rating"))
    if rating is not None and not (0 < rating <= 5):
        raise ValueError("Ongeldige Vivino-score")
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE wines SET
                    vivino=COALESCE(%s, vivino),
                    producer=COALESCE(%s, producer),
                    alcohol=COALESCE(%s, alcohol),
                    region=COALESCE(NULLIF(region,''), %s),
                    country=COALESCE(NULLIF(country,''), %s),
                    vivino_wine_id=%s, vivino_vintage_id=%s, vivino_ratings_count=%s,
                    updatedat=%s
                WHERE id=%s AND owner_id=%s
            """, (
                rating,
                (c.get("winery") or "").strip() or None,
                number_or_none(c.get("alcohol")),
                (c.get("region") or "").strip() or None,
                (c.get("country") or "").strip() or None,
                number_or_none(c.get("wineId"), integer=True),
                number_or_none(c.get("vintageId"), integer=True),
                number_or_none(c.get("ratingsCount"), integer=True),
                int(time.time()),
                wine_id, owner_id,
            ))
            if cur.rowcount == 0:
                raise ValueError(f"Wijn ID {wine_id} niet gevonden")
        conn.commit()
    return get_wine_row(wine_id, owner_id)


def save_drink_window(wine_id: int, owner_id: int, drink_from, drink_to, reason: str = None, confirmed: bool = False) -> dict:
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE wines SET drink_from=%s, drink_to=%s, drink_confirmed=%s, drink_reason=%s, updatedat=%s
                WHERE id=%s AND owner_id=%s
            """, (
                number_or_none(drink_from, integer=True),
                number_or_none(drink_to, integer=True),
                bool(confirmed),
                (reason or "").strip()[:300] or None,
                int(time.time()),
                wine_id, owner_id,
            ))
            if cur.rowcount == 0:
                raise ValueError(f"Wijn ID {wine_id} niet gevonden")
        conn.commit()
    return get_wine_row(wine_id, owner_id)


def add_pairing(wine_id: int, owner_id: int, dish: str, why: str = "") -> dict:
    import json
    entry = {"id": int(time.time() * 1000), "dish": dish.strip()[:120], "why": (why or "").strip()[:300], "savedAt": int(time.time())}
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE wines SET pairings = COALESCE(pairings, '[]'::jsonb) || %s::jsonb WHERE id=%s AND owner_id=%s",
                (json.dumps([entry], ensure_ascii=False), wine_id, owner_id),
            )
            if cur.rowcount == 0:
                raise ValueError(f"Wijn ID {wine_id} niet gevonden")
        conn.commit()
    return get_wine_row(wine_id, owner_id)


def remove_pairing(wine_id: int, owner_id: int, pairing_id: int) -> dict:
    import json
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT pairings FROM wines WHERE id=%s AND owner_id=%s", (wine_id, owner_id))
            row = cur.fetchone()
            if not row:
                raise ValueError(f"Wijn ID {wine_id} niet gevonden")
            kept = [p for p in (row["pairings"] or []) if p.get("id") != pairing_id]
            cur.execute("UPDATE wines SET pairings=%s::jsonb WHERE id=%s AND owner_id=%s",
                        (json.dumps(kept, ensure_ascii=False), wine_id, owner_id))
        conn.commit()
    return get_wine_row(wine_id, owner_id)
