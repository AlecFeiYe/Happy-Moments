"""Read complete moments and their participants from a single SQLite snapshot."""

import unicodedata

from journal_titles import display_title


def name_key(name):
    return unicodedata.normalize("NFKC", name).strip().casefold()


def load_entries(db, *, event_id=None, person_id=None, day=None, limit=None, offset=0):
    clauses, params = [], []
    if any(key is not None and not 0 < key < 2**63 for key in (event_id, person_id)):
        return []
    if event_id is not None:
        clauses.append("e.id = ?")
        params.append(event_id)
    if person_id is not None:
        clauses.append("""EXISTS (SELECT 1 FROM entry_participants link
                              WHERE link.entry_id=e.id AND link.person_id=?)""")
        params.append(person_id)
    if day is not None:
        clauses.append("e.date = ?")
        params.append(day)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    paging = ""
    if limit is not None or offset:
        paging = " LIMIT ? OFFSET ?"
        params.extend([limit if limit is not None else -1, offset])
    # Apply pagination to events before joining, so even the last event on a
    # page contains every participant. Keep all event/person data in one read.
    sql = f"""
        WITH selected AS (
            SELECT e.* FROM entries e {where} ORDER BY e.date DESC, e.id DESC {paging}
        )
        SELECT e.id, e.date, e.title, e.description, e.solo_score, e.is_private,
               p.id, p.name, ep.score, ep.note
        FROM selected e LEFT JOIN entry_participants ep ON ep.entry_id=e.id
        LEFT JOIN persons p ON p.id=ep.person_id
        ORDER BY e.date DESC, e.id DESC, ep.position
    """
    entries = {}
    for key, date, title, description, solo, is_private, person, name, score, note in db.execute(sql, params):
        if key not in entries:
            entries[key] = dict(id=key, date=date, title=title, description=description,
                                solo_score=solo, is_private=bool(is_private), participants=[])
        if person is not None:
            entries[key]["participants"].append(dict(id=person, name=name, score=score, note=note))
    for entry in entries.values():
        guests = entry["participants"]
        entry["display_title"] = display_title(entry["title"], entry["description"], [p["name"] for p in guests])
        entry["score"] = sum(p["score"] or 0 for p in guests) if guests else entry["solo_score"] or 0
        entry["person_id"] = guests[0]["id"] if len(guests) == 1 else None
        entry["name"] = guests[0]["name"] if len(guests) == 1 else None
    return list(entries.values())


def save_entry(db, form, participants, solo_score, entry_id=None):
    """Save validated values. The caller commits or rolls back the whole write."""
    values = (form["date"], form["title"], form["description"], solo_score, form["is_private"])
    if entry_id is None:
        entry_id = db.execute(
            "INSERT INTO entries(date,title,description,solo_score,is_private) VALUES (?,?,?,?,?)", values
        ).lastrowid
    else:
        updated = db.execute(
            "UPDATE entries SET date=?,title=?,description=?,solo_score=?,is_private=? WHERE id=?", (*values, entry_id)
        )
        if updated.rowcount == 0:
            raise LookupError("moment no longer exists")
        db.execute("DELETE FROM entry_participants WHERE entry_id=?", (entry_id,))
    saved, reused = [], []
    for position, participant in enumerate(participants):
        key = name_key(participant["name"])
        added = db.execute(
            "INSERT INTO persons(name, name_key) VALUES (?, ?) ON CONFLICT(name_key) DO NOTHING",
            (participant["name"], key),
        )
        person_id, name = db.execute("SELECT id,name FROM persons WHERE name_key=?", (key,)).fetchone()
        if added.rowcount == 0:
            reused.append(name)
        db.execute(
            "INSERT INTO entry_participants(entry_id,person_id,position,score,note) VALUES (?,?,?,?,?)",
            (entry_id, person_id, position, participant["score"], participant["note"]),
        )
        saved.append(person_id)
    return entry_id, saved, reused
