CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE mechanism(
  id TEXT PRIMARY KEY, kind TEXT, title TEXT, definition TEXT, includes TEXT, excludes TEXT,
  function TEXT, mode TEXT, condition TEXT, origin TEXT, fixed_on TEXT, scope TEXT, filter TEXT,
  funnel TEXT, calibration TEXT) WITHOUT ROWID;
CREATE TABLE signal(
  id TEXT PRIMARY KEY, mechanism_id TEXT, make TEXT, family TEXT, state TEXT, codes TEXT,
  cohort_id TEXT, first_year INTEGER, last_year INTEGER, alone_month TEXT, corrected_month TEXT,
  complaints INTEGER, reports INTEGER, reports_when_flagged INTEGER, peak_log10_e REAL,
  first_report TEXT, recalled_later TEXT, recalled_on TEXT, months_ahead INTEGER,
  known_when_flagged TEXT, severity TEXT, position INTEGER, hypothesis TEXT,
  publicity_share REAL) WITHOUT ROWID;
CREATE TABLE cohort(
  signal_id TEXT, cohort_id TEXT, first_year INTEGER, last_year INTEGER, registered_month TEXT,
  alone_month TEXT, corrected_month TEXT, complaints INTEGER, reports INTEGER, expected REAL,
  peak_log10_e REAL);
CREATE TABLE look(
  signal_id TEXT, cohort_id TEXT, month TEXT, complaints INTEGER, reports INTEGER, log10_e REAL,
  hypotheses INTEGER, alone INTEGER, corrected INTEGER);
CREATE TABLE baseline(
  signal_id TEXT, kind TEXT, label TEXT, cohort_id TEXT, alone_month TEXT, corrected_month TEXT,
  complaints INTEGER, reports INTEGER);
CREATE TABLE source_summary(
  mechanism_id TEXT, kind TEXT, label TEXT, cohorts INTEGER, models INTEGER, recalled INTEGER);
CREATE TABLE complaint(
  id INTEGER PRIMARY KEY, key TEXT UNIQUE, odino TEXT, make TEXT, family TEXT, model TEXT, model_year INTEGER,
  visible_from TEXT, visibility_basis TEXT, received TEXT, failed TEXT, crash INTEGER,
  fire INTEGER, injured INTEGER, deaths INTEGER, components TEXT, channel TEXT, text TEXT,
  text_sha256 TEXT, redacted INTEGER);
CREATE TABLE decision(
  complaint_key TEXT, mechanism_id TEXT, outcome TEXT, basis TEXT, signal_id TEXT,
  PRIMARY KEY(complaint_key, mechanism_id)) WITHOUT ROWID;
CREATE TABLE reading(
  complaint_key TEXT, mechanism_id TEXT, position INTEGER, model TEXT, raw_verdict TEXT,
  verdict TEXT, denied INTEGER, rejected TEXT, artifact_id TEXT);
CREATE TABLE span(
  complaint_key TEXT, mechanism_id TEXT, kind TEXT, value TEXT, start INTEGER, stop INTEGER,
  quote TEXT, model TEXT, artifact_id TEXT);
CREATE TABLE link(
  signal_id TEXT, type TEXT, source TEXT, target TEXT, incidents INTEGER, status TEXT,
  complaint_keys TEXT, document TEXT);
CREATE TABLE event(
  signal_id TEXT, day TEXT, type TEXT, number TEXT, title TEXT, matches INTEGER, quote TEXT);
CREATE TABLE statement(
  signal_id TEXT, section TEXT, position INTEGER, text TEXT, refs TEXT);
CREATE TABLE trust(mechanism_id TEXT, key TEXT, value TEXT, PRIMARY KEY(mechanism_id, key));
CREATE TABLE joined(complaint_key TEXT, mechanism_id TEXT, signal_id TEXT);
CREATE TABLE citation(
  source TEXT, source_day TEXT, target TEXT, target_day TEXT, PRIMARY KEY(source, target))
  WITHOUT ROWID;
CREATE TABLE document(
  number TEXT PRIMARY KEY, manufacturer TEXT, visible_from TEXT, affected INTEGER, defect TEXT,
  consequence TEXT, remedy TEXT, text_sha256 TEXT) WITHOUT ROWID;
CREATE TABLE filing(
  number TEXT PRIMARY KEY, kind TEXT, title TEXT, written TEXT, visible_from TEXT, url TEXT,
  note TEXT, pages TEXT, text_sha256 TEXT, file_sha256 TEXT) WITHOUT ROWID;
CREATE TABLE taxonomy(
  axis TEXT, node TEXT, definition TEXT, covers TEXT, leaves_out TEXT, PRIMARY KEY(axis, node));
CREATE VIRTUAL TABLE definition_text USING fts5(
  kind UNINDEXED, id UNINDEXED, text, tokenize='porter unicode61');
CREATE TABLE benchmark_case(position INTEGER PRIMARY KEY, action_number TEXT, result TEXT);
CREATE INDEX look_by_cohort ON look(signal_id, cohort_id, month);
CREATE INDEX decision_by_signal ON decision(signal_id, outcome);
CREATE INDEX span_by_complaint ON span(complaint_key, mechanism_id);
CREATE INDEX reading_by_complaint ON reading(complaint_key, mechanism_id);
CREATE INDEX statement_by_signal ON statement(signal_id, section, position);
CREATE VIRTUAL TABLE complaint_text USING fts5(
  text, content='', tokenize='porter unicode61', prefix='2 3');
CREATE INDEX citation_by_target ON citation(target);
CREATE INDEX complaint_by_vehicle ON complaint(make, family, model_year);
