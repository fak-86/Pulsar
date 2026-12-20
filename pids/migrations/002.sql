CREATE TABLE event_topics (
    topic_id INTEGER NOT NULL REFERENCES configs ON DELETE CASCADE,
    event_id INTEGER NOT NULL REFERENCES events ON DELETE CASCADE,
    PRIMARY KEY(topic_id,event_id)
) WITHOUT ROWID;
CREATE INDEX event_topics_event ON event_topics(event_id);
