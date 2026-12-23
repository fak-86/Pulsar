"""Topic words for the sample data in these tests, kept apart from the shipped defaults."""

import pytest

from pids import db

SAMPLE_KEYWORDS = ["volleyball"]
SAMPLE_RELATED = ["sports tracking"]
SAMPLE_PREFERENCES = ["排球", "volleyball", "player tracking", "ball tracking"]


@pytest.fixture(autouse=True)
def sample_topics(monkeypatch):
    defaults = db.initial_topics

    def topics():
        found = defaults()
        for topic in found:
            if topic.name == "電腦視覺":
                topic.keywords.extend(SAMPLE_KEYWORDS)
                topic.related.extend(SAMPLE_RELATED)
                topic.preferences.extend(SAMPLE_PREFERENCES)
        return found

    monkeypatch.setattr(db, "initial_topics", topics)
