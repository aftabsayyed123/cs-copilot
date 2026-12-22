from app.db import Article, Base, Tenant, make_engine, make_sessionmaker
from app.kb import search_articles


def test_search_ranks_and_stays_inside_the_tenant(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'kb.sqlite'}")
    Base.metadata.create_all(engine)
    with make_sessionmaker(engine)() as session:
        session.add_all([Tenant(id="a", name="A"), Tenant(id="b", name="B")])
        session.flush()
        session.add_all([
            Article(tenant_id="a", title="Refund policy", body="Refunds within 30 days to the original payment method."),
            Article(tenant_id="a", title="Delivery times", body="Standard delivery takes 3-5 days."),
            Article(tenant_id="b", title="Refund rules", body="Refund refund refund."),
        ])
        session.commit()
        results = search_articles(session, "a", "I want a refund for my order")
        assert [r.title for r in results] == ["Refund policy"]
        assert search_articles(session, "a", "quantum physics") == []
        session.add(Article(tenant_id="a", title="Network outage", body="During a network outage check the status page."))
        session.commit()
        assert search_articles(session, "a", "our office internet is down")[0].title == "Network outage"
