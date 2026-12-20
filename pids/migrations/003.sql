-- Expand the original arXiv preset once. An empty query follows the code default.
CREATE TEMP TABLE arxiv_presets AS
    SELECT id, json_extract(body, '$.query') AS query
    FROM configs
    WHERE section = 'sources'
      AND json_extract(body, '$.kind') = 'arxiv'
      AND json_extract(body, '$.query') IN ('cs.AI,cs.CV,cs.CL,cs.LG,eess.AS', '');

UPDATE configs
SET body = json_set(body, '$.query', 'cs.AI,cs.CV,cs.CL,cs.LG,eess.AS,cs.RO')
WHERE id IN (SELECT id FROM arxiv_presets WHERE query <> '');

-- Fetch a full initial window for the new category, as for a source edit.
DELETE FROM health WHERE id IN (SELECT id FROM arxiv_presets);
DROP TABLE arxiv_presets;
