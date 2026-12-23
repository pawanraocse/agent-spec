-- schema v7: delete the demo rows that `agent-spec-platform.py seed` wrote before 2.2.1. The labels
-- that told them from real data are gone, so the dashboard would count them as measured.
DELETE FROM steps WHERE request_id IN (SELECT request_id FROM requests WHERE source = 'demo_seed');
DELETE FROM requests WHERE source = 'demo_seed';
DELETE FROM traces WHERE source = 'demo_seed';
DELETE FROM graph_stats WHERE sha = 'demo';
DELETE FROM memory_facts WHERE fact_id = 'demo-fact-1';
DELETE FROM experiences WHERE exp_id = 'demo-exp-1';
