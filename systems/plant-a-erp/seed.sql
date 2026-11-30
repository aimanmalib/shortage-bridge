-- Plant A regional ERP: schema + seed data. ALL DATA IS FICTIONAL (invented part numbers, no real company or manufacturer).
-- Plant A counts every part in each (EA) and spells revisions as a bare letter ("B").
-- Times are local plant time, ISO 8601 with offset. Build the database with scripts/seed.sh.

CREATE TABLE parts (
  part_no       TEXT PRIMARY KEY,
  description   TEXT NOT NULL,
  current_rev   TEXT NOT NULL,
  uom           TEXT NOT NULL DEFAULT 'EA',
  commodity     TEXT NOT NULL,
  critical_line INTEGER            -- production line that stops when this part runs out; NULL = not critical
);

CREATE TABLE inventory (
  part_no     TEXT NOT NULL REFERENCES parts(part_no),
  rev         TEXT NOT NULL,
  location    TEXT NOT NULL,
  on_hand_ea  INTEGER NOT NULL CHECK (on_hand_ea >= 0),
  PRIMARY KEY (part_no, rev, location)
);

CREATE TABLE work_orders (
  wo_id     TEXT PRIMARY KEY,
  line      INTEGER NOT NULL,
  product   TEXT NOT NULL,
  qty       INTEGER NOT NULL,
  due_at    TEXT NOT NULL,
  status    TEXT NOT NULL CHECK (status IN ('planned', 'released', 'closed')),
  priority  TEXT NOT NULL CHECK (priority IN ('critical', 'normal'))
);

CREATE TABLE wo_lines (
  wo_id          TEXT NOT NULL REFERENCES work_orders(wo_id) ON DELETE CASCADE,
  part_no        TEXT NOT NULL REFERENCES parts(part_no),
  rev_required   TEXT NOT NULL,
  required_ea    INTEGER NOT NULL,
  allocated_ea   INTEGER NOT NULL,   -- already reserved from plant A stock by the nightly MRP run
  PRIMARY KEY (wo_id, part_no)
);

-- Cross-reference to other plants. Only plant A keeps this table; plant B has never heard of plant A part numbers.
CREATE TABLE xref (
  part_no          TEXT NOT NULL REFERENCES parts(part_no),
  plant            TEXT NOT NULL,
  external_code    TEXT NOT NULL,
  external_uom     TEXT NOT NULL,
  ea_per_external  INTEGER NOT NULL,
  rev_format       TEXT NOT NULL,    -- how the other plant spells a revision; {rev} is the plant A letter
  status           TEXT NOT NULL CHECK (status IN ('active', 'obsolete')),
  PRIMARY KEY (part_no, plant, external_code)
);

-- One-way supersession: new_rev may be used where old_rev is required. Never the other way round.
CREATE TABLE supersession (
  part_no     TEXT NOT NULL REFERENCES parts(part_no),
  old_rev     TEXT NOT NULL,
  new_rev     TEXT NOT NULL,
  effective   TEXT NOT NULL,
  PRIMARY KEY (part_no, old_rev, new_rev)
);

CREATE TABLE lanes (
  lane_id            TEXT PRIMARY KEY,
  origin_plant       TEXT NOT NULL,
  destination_plant  TEXT NOT NULL,
  mode               TEXT NOT NULL,
  transit_minutes    INTEGER NOT NULL,
  departs            TEXT NOT NULL
);

CREATE TABLE transfer_requests (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  part_no       TEXT NOT NULL REFERENCES parts(part_no),
  rev           TEXT NOT NULL,
  qty_ea        INTEGER NOT NULL CHECK (qty_ea > 0),
  from_plant    TEXT NOT NULL,
  to_plant      TEXT NOT NULL,
  source_ref    TEXT,
  wo_id         TEXT,
  needed_by     TEXT,
  note          TEXT,
  status        TEXT NOT NULL CHECK (status IN ('draft', 'released')),
  created_at    TEXT NOT NULL,
  released_at   TEXT,
  released_by   TEXT
);

CREATE TABLE audit_log (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  at      TEXT NOT NULL,
  actor   TEXT NOT NULL,
  action  TEXT NOT NULL
);

INSERT INTO parts VALUES
 ('BRK-CAL-1042', 'Caliper bracket, front, 54 mm',          'B', 'EA', 'bracket',   2),
 ('BRK-PIS-2210', 'Caliper piston, 54 mm, phenolic',        'C', 'EA', 'piston',    2),
 ('BRK-SEA-3305', 'Piston seal kit, 54 mm',                 'B', 'EA', 'seal',      2),
 ('BRK-PAD-4120', 'Pad backing plate, front',               'B', 'EA', 'pad',       2),
 ('BRK-BLD-5017', 'Bleed screw M10',                        'A', 'EA', 'fastener',  2),
 ('BRK-CAL-1043', 'Caliper bracket, rear, 38 mm',           'A', 'EA', 'bracket',   NULL),
 ('BRK-PIS-2211', 'Caliper piston, 38 mm',                  'A', 'EA', 'piston',    NULL),
 ('BRK-SEA-3306', 'Piston seal kit, 38 mm',                 'A', 'EA', 'seal',      NULL),
 ('BRK-PAD-4121', 'Pad backing plate, rear',                'A', 'EA', 'pad',       NULL),
 ('BRK-DSC-7011', 'Brake disc, vented, 300 mm',             'A', 'EA', 'disc',      NULL),
 ('BRK-DSC-7012', 'Brake disc, solid, 280 mm',              'A', 'EA', 'disc',      NULL),
 ('BRK-SHM-4130', 'Anti-squeal shim, front',                'A', 'EA', 'pad',       NULL),
 ('BRK-SHM-4131', 'Anti-squeal shim, rear',                 'A', 'EA', 'pad',       NULL),
 ('BRK-PIN-5530', 'Guide pin, front',                       'A', 'EA', 'fastener',  NULL),
 ('BRK-PIN-5531', 'Guide pin, rear',                        'A', 'EA', 'fastener',  NULL),
 ('BRK-CLP-5541', 'Pad retaining clip',                     'B', 'EA', 'pad',       NULL),
 ('BRK-BOO-3318', 'Guide pin boot',                         'A', 'EA', 'seal',      NULL),
 ('BRK-BOO-3319', 'Piston dust boot, 54 mm',                'A', 'EA', 'seal',      NULL),
 ('BRK-SNS-8802', 'Pad wear sensor',                        'A', 'EA', 'electrical', NULL),
 ('BRK-SPR-5560', 'Anti-rattle spring',                     'A', 'EA', 'pad',       NULL),
 ('BRK-HOS-6620', 'Brake hose, front, 410 mm',              'A', 'EA', 'hose',      NULL),
 ('BRK-HOS-6621', 'Brake hose, rear, 360 mm',               'A', 'EA', 'hose',      NULL),
 ('BRK-BNJ-6630', 'Banjo bolt M10x1.0',                     'A', 'EA', 'fastener',  NULL),
 ('BRK-WSH-6631', 'Copper sealing washer M10',              'A', 'EA', 'fastener',  NULL),
 ('BRK-CAP-5018', 'Bleed screw cap',                        'A', 'EA', 'fastener',  NULL),
 ('BRK-BOL-5590', 'Caliper mounting bolt M12',              'A', 'EA', 'fastener',  NULL),
 ('BRK-BOL-5591', 'Bracket bolt M14',                       'A', 'EA', 'fastener',  NULL),
 ('BRK-HSG-1101', 'Caliper housing, front, cast',           'C', 'EA', 'housing',   NULL),
 ('BRK-HSG-1102', 'Caliper housing, rear, cast',            'B', 'EA', 'housing',   NULL),
 ('BRK-PAD-4300', 'Friction pad set, front',                'A', 'EA', 'pad',       NULL),
 ('BRK-PAD-4301', 'Friction pad set, rear',                 'A', 'EA', 'pad',       NULL),
 ('BRK-LBL-9001', 'Assembly label',                         'A', 'EA', 'packaging', NULL),
 ('BRK-GRS-9100', 'Silicone grease sachet',                 'A', 'EA', 'consumable', NULL),
 ('BRK-PKG-9201', 'Shipping tray, front caliper',           'A', 'EA', 'packaging', NULL),
 ('BRK-PKG-9202', 'Shipping tray, rear caliper',            'A', 'EA', 'packaging', NULL),
 ('BRK-PKG-9210', 'Inner carton',                           'A', 'EA', 'packaging', NULL),
 ('BRK-EPB-8001', 'Parking brake actuator',                 'A', 'EA', 'electrical', NULL),
 ('BRK-EPB-8002', 'Actuator harness',                       'A', 'EA', 'electrical', NULL),
 ('BRK-SHD-7100', 'Dust shield, front',                     'A', 'EA', 'stamping',  NULL),
 ('BRK-SHD-7101', 'Dust shield, rear',                      'A', 'EA', 'stamping',  NULL);

INSERT INTO inventory VALUES
 ('BRK-CAL-1042', 'B', 'A-RM-01', 480),
 ('BRK-CAL-1042', 'A', 'A-QH-02', 220),
 ('BRK-PIS-2210', 'C', 'A-RM-03', 600),
 ('BRK-PIS-2210', 'B', 'A-RM-04', 140),
 ('BRK-SEA-3305', 'B', 'A-RM-05', 720),
 ('BRK-SEA-3305', 'A', 'A-RM-05', 200),
 ('BRK-PAD-4120', 'B', 'A-RM-06', 1500),
 ('BRK-BLD-5017', 'A', 'A-RM-07', 2400),
 ('BRK-HSG-1101', 'C', 'A-RM-08', 960),
 ('BRK-PAD-4300', 'A', 'A-RM-10', 900),
 ('BRK-SHM-4130', 'A', 'A-RM-10', 2000),
 ('BRK-CLP-5541', 'B', 'A-RM-11', 2400),
 ('BRK-BOO-3319', 'A', 'A-RM-05', 800),
 ('BRK-HOS-6620', 'A', 'A-RM-12', 420),
 ('BRK-BNJ-6630', 'A', 'A-RM-12', 1500),
 ('BRK-WSH-6631', 'A', 'A-RM-12', 3000),
 ('BRK-DSC-7011', 'A', 'A-RM-14', 340),
 ('BRK-PIN-5530', 'A', 'A-RM-07', 1800),
 ('BRK-SNS-8802', 'A', 'A-RM-15', 650),
 ('BRK-SPR-5560', 'A', 'A-RM-11', 1200);

INSERT INTO work_orders VALUES
 ('WO-24109', 2, 'CAL-ASSY-FR-54', 300, '2026-12-04T06:00:00+08:00', 'closed',   'normal'),
 ('WO-24117', 2, 'CAL-ASSY-FR-54', 480, '2026-12-08T06:00:00+08:00', 'released', 'critical'),
 ('WO-24118', 2, 'CAL-ASSY-FR-54', 240, '2026-12-08T14:00:00+08:00', 'released', 'normal'),
 ('WO-24119', 1, 'PAD-KIT-FR',     600, '2026-12-08T22:00:00+08:00', 'released', 'normal'),
 ('WO-24120', 2, 'SEAL-SVC-54',    400, '2026-12-09T06:00:00+08:00', 'released', 'normal'),
 ('WO-24121', 3, 'HOSE-KIT-F',     300, '2026-12-09T18:00:00+08:00', 'planned',  'normal'),
 ('WO-24122', 1, 'DISC-PAIR-300',  150, '2026-12-10T10:00:00+08:00', 'planned',  'normal'),
 ('WO-24123', 2, 'CAL-ASSY-FR-54', 360, '2026-12-11T06:00:00+08:00', 'planned',  'normal');

INSERT INTO wo_lines VALUES
 ('WO-24109', 'BRK-CAL-1042', 'B', 300, 300),
 ('WO-24109', 'BRK-PIS-2210', 'C', 600, 600),
 ('WO-24117', 'BRK-CAL-1042', 'B', 480, 480),
 ('WO-24117', 'BRK-PIS-2210', 'C', 960, 600),
 ('WO-24117', 'BRK-SEA-3305', 'B', 480, 480),
 ('WO-24117', 'BRK-BLD-5017', 'A', 480, 480),
 ('WO-24117', 'BRK-HSG-1101', 'C', 480, 480),
 ('WO-24118', 'BRK-CAL-1042', 'B', 240, 0),
 ('WO-24118', 'BRK-PIS-2210', 'C', 480, 480),
 ('WO-24118', 'BRK-SEA-3305', 'B', 240, 240),
 ('WO-24118', 'BRK-BLD-5017', 'A', 240, 240),
 ('WO-24118', 'BRK-HSG-1101', 'C', 240, 240),
 ('WO-24119', 'BRK-PAD-4300', 'A', 600, 600),
 ('WO-24119', 'BRK-SHM-4130', 'A', 1200, 1200),
 ('WO-24119', 'BRK-CLP-5541', 'B', 1200, 1200),
 ('WO-24120', 'BRK-SEA-3305', 'A', 400, 200),
 ('WO-24120', 'BRK-BOO-3319', 'A', 400, 400),
 ('WO-24121', 'BRK-HOS-6620', 'A', 600, 420),
 ('WO-24121', 'BRK-BNJ-6630', 'A', 600, 600),
 ('WO-24121', 'BRK-WSH-6631', 'A', 1200, 1200),
 ('WO-24122', 'BRK-DSC-7011', 'A', 300, 300),
 ('WO-24123', 'BRK-CAL-1042', 'B', 360, 0),
 ('WO-24123', 'BRK-PIS-2210', 'C', 720, 720);

INSERT INTO xref VALUES
 ('BRK-CAL-1042', 'B', 'KB-30417', 'BOX', 12, 'REV-{rev}', 'active'),
 ('BRK-CAL-1042', 'B', 'KB-29871', 'BOX', 12, 'REV-{rev}', 'obsolete'),
 ('BRK-PIS-2210', 'B', 'KB-30588', 'BOX', 12, 'REV-{rev}', 'active'),
 ('BRK-SEA-3305', 'B', 'KB-31102', 'BOX', 12, 'REV-{rev}', 'active'),
 ('BRK-PAD-4120', 'B', 'KB-30655', 'BOX', 12, 'REV-{rev}', 'active'),
 ('BRK-BLD-5017', 'B', 'KB-31940', 'BOX', 12, 'REV-{rev}', 'active'),
 ('BRK-DSC-7011', 'B', 'KB-40210', 'BOX', 12, 'REV-{rev}', 'active'),
 ('BRK-SHM-4130', 'B', 'KB-30671', 'BOX', 12, 'REV-{rev}', 'active'),
 ('BRK-PIN-5530', 'B', 'KB-31215', 'BOX', 12, 'REV-{rev}', 'active'),
 ('BRK-CLP-5541', 'B', 'KB-31228', 'BOX', 12, 'REV-{rev}', 'active'),
 ('BRK-BOO-3318', 'B', 'KB-31150', 'BOX', 12, 'REV-{rev}', 'active'),
 ('BRK-SNS-8802', 'B', 'KB-52009', 'BOX', 12, 'REV-{rev}', 'active'),
 ('BRK-SPR-5560', 'B', 'KB-31277', 'BOX', 12, 'REV-{rev}', 'active');

INSERT INTO supersession VALUES
 ('BRK-CAL-1042', 'A', 'B', '2026-06-01'),
 ('BRK-PIS-2210', 'B', 'C', '2026-09-15'),
 ('BRK-SEA-3305', 'A', 'B', '2026-03-01'),
 ('BRK-HSG-1101', 'B', 'C', '2026-08-01'),
 ('BRK-CLP-5541', 'A', 'B', '2025-11-01');

INSERT INTO lanes VALUES
 ('LN-B2A-TRK', 'B', 'A', 'truck', 540, 'Leaves plant B at each plant B shipping cutoff'),
 ('LN-A2B-TRK', 'A', 'B', 'truck', 600, 'Leaves plant A daily at 18:00');

INSERT INTO audit_log (at, actor, action) VALUES
 ('2026-12-07T02:00:00+08:00', 'mrp-batch', 'Nightly MRP allocation run completed');
