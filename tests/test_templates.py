from whatsduo.core.templates import MAX_TEMPLATES, MessageTemplate, TemplateStore


def test_add_search_update_remove():
    store = TemplateStore()
    first = store.add("  Out of   office ", "  I am away today.  ", now=100.0)
    assert first.title == "Out of office"
    assert first.body == "I am away today."
    assert first.created_ts == 100.0
    store.add("Greeting", "Hello!", now=200.0)
    assert [t.title for t in store.search("office")] == ["Out of office"]
    assert len(store.search("")) == 2
    store.update(first.id, title="OOO", body="Back tomorrow")
    assert store.get(first.id).title == "OOO"
    assert store.remove(first.id) is True
    assert store.remove(first.id) is False
    assert len(store.records) == 1


def test_validation_and_bounds():
    store = TemplateStore(max_items=2)
    for bad in (("", "body"), ("title", ""), ("   ", "   ")):
        try:
            store.add(*bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"expected ValueError for {bad!r}")
    store.add("One", "Body")
    store.add("Two", "Body")
    try:
        store.add("Three", "Body")
    except ValueError:
        pass
    else:
        raise AssertionError("template limit not enforced")
    store.clear()
    assert store.as_dicts() == []
    assert MAX_TEMPLATES >= 2


def test_store_writes_through_to_config_list():
    config_list = []
    store = TemplateStore(config_list)
    store.add("Greeting", "Hello")
    assert len(config_list) == 1
    assert config_list[0].title == "Greeting"


def test_from_dict_validation_and_roundtrip():
    assert MessageTemplate.from_dict({"id": "x", "title": "t", "body": "b"}) is not None
    assert MessageTemplate.from_dict({"id": "", "title": "t", "body": "b"}) is None
    assert MessageTemplate.from_dict({"id": "x", "title": "", "body": "b"}) is None
    assert MessageTemplate.from_dict({"id": "x", "title": "t", "body": "b", "created_ts": "bad"}).created_ts == 0.0
    assert MessageTemplate.from_dict({"id": "x", "title": "t", "body": "b", "created_ts": float("inf")}).created_ts == 0.0
    template = MessageTemplate("x", "t", "b", 1.0)
    assert MessageTemplate.from_dict(template.to_dict()).to_dict() == template.to_dict()
