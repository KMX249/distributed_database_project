from app import init_db


def test_split_points_cut_the_uuid_space_evenly():
    pts = init_db.split_points(8)
    assert len(pts) == 7
    assert pts[0].startswith("2") and pts[-1].startswith("e")
    assert pts == sorted(pts)


def test_distribute_covers_every_table_and_the_ledger_index():
    sent = []

    class Conn:
        def execute(self, sql):
            sent.append(sql)

    init_db.distribute(Conn())
    assert sum("SPLIT AT" in q for q in sent) == len(init_db.DISTRIBUTED)
    assert any(q.startswith("ALTER INDEX ledger_entries@one_entry_per_side SPLIT AT") for q in sent)
    assert sum("SCATTER" in q for q in sent) == 3          # tables only, not the index
