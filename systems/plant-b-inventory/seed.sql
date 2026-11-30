-- Plant B inventory (fictional). Plant B counts in boxes, spells revisions "REV-x", stores stock as lots in rack-bins
-- at two docks, and has never heard of plant A part numbers. Every code, name and number here is invented.

CREATE TABLE items (
  item_code   TEXT PRIMARY KEY,           -- plant B code, e.g. KB-30588
  descr       TEXT NOT NULL,
  family      TEXT NOT NULL,
  uom         TEXT NOT NULL DEFAULT 'BX', -- plant B stocks and ships whole boxes
  box_qty     INTEGER NOT NULL CHECK (box_qty > 0),
  active      INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE lots (
  lot_no      TEXT PRIMARY KEY,
  item_code   TEXT NOT NULL REFERENCES items(item_code),
  rev         TEXT NOT NULL,              -- 'REV-A', 'REV-B', ...
  qty_boxes   INTEGER NOT NULL CHECK (qty_boxes >= 0),
  rack_bin    TEXT NOT NULL,              -- 'R04-B12' (main dock) or 'AX-02-07' (annex)
  dock        TEXT NOT NULL REFERENCES shipping_cutoffs(dock),
  received_on TEXT NOT NULL
);

CREATE TABLE reservations (
  res_no      TEXT PRIMARY KEY,
  item_code   TEXT NOT NULL REFERENCES items(item_code),
  lot_no      TEXT NOT NULL REFERENCES lots(lot_no),
  qty_boxes   INTEGER NOT NULL CHECK (qty_boxes > 0),
  for_order   TEXT NOT NULL,              -- plant B's own sales/production order
  need_date   TEXT NOT NULL
);

CREATE TABLE shipping_cutoffs (
  dock        TEXT PRIMARY KEY,
  cutoff_local TEXT NOT NULL,             -- 'HH:MM' in the plant's local time
  utc_offset  TEXT NOT NULL,
  days        TEXT NOT NULL,              -- e.g. 'MON-SAT'
  note        TEXT NOT NULL
);

-- Quality holds exist in the data from day one; only the endpoint that reads them arrives with the live update patch.
CREATE TABLE quality_holds (
  hold_no     TEXT PRIMARY KEY,
  lot_no      TEXT NOT NULL REFERENCES lots(lot_no),
  reason      TEXT NOT NULL,
  placed_at   TEXT NOT NULL,
  placed_by   TEXT NOT NULL,
  released_at TEXT
);

CREATE TABLE audit (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  at          TEXT NOT NULL,
  who         TEXT NOT NULL,
  what        TEXT NOT NULL
);

INSERT INTO shipping_cutoffs VALUES
 ('MAIN',  '16:00', '+08:00', 'MON-SAT', 'Inter-plant truck leaves the main dock once a day at cutoff'),
 ('ANNEX', '11:00', '+08:00', 'MON-SAT', 'Annex stock is shuttled out once a day at cutoff; nothing leaves after it');

INSERT INTO items VALUES
 ('KB-30417', 'Caliper bracket, front, cast',        'BRAKE-CAL', 'BX', 12, 1),
 ('KB-29871', 'Caliper bracket, front (old code)',   'BRAKE-CAL', 'BX', 12, 0),
 ('KB-30588', 'Piston 54mm phenolic',                'BRAKE-CAL', 'BX', 12, 1),
 ('KB-31102', 'Piston seal 54mm EPDM',               'BRAKE-SEAL','BX', 12, 1),
 ('KB-30655', 'Pad set, front, low-metallic',        'BRAKE-PAD', 'BX', 12, 1),
 ('KB-31940', 'Bleed screw M10',                     'BRAKE-CAL', 'BX', 12, 1),
 ('KB-40210', 'Rotor 300mm vented',                  'BRAKE-DSC', 'BX', 12, 1),
 ('KB-30671', 'Pad shim, front',                     'BRAKE-PAD', 'BX', 12, 1),
 ('KB-31215', 'Guide pin, caliper',                  'BRAKE-CAL', 'BX', 12, 1),
 ('KB-31228', 'Pad retaining clip',                  'BRAKE-PAD', 'BX', 12, 1),
 ('KB-31150', 'Guide pin boot',                      'BRAKE-SEAL','BX', 12, 1),
 ('KB-52009', 'Wear sensor, front',                  'BRAKE-ELE', 'BX', 12, 1),
 ('KB-31277', 'Anti-rattle spring',                  'BRAKE-PAD', 'BX', 12, 1),
 ('KB-60114', 'Drum 230mm',                          'BRAKE-DRM', 'BX', 4,  1),
 ('KB-60120', 'Shoe set, rear drum',                 'BRAKE-DRM', 'BX', 6,  1),
 ('KB-60133', 'Wheel cylinder 19mm',                 'BRAKE-DRM', 'BX', 12, 1),
 ('KB-60141', 'Adjuster kit, rear drum',             'BRAKE-DRM', 'BX', 12, 1),
 ('KB-61002', 'Master cylinder 22mm',                'BRAKE-HYD', 'BX', 6,  1),
 ('KB-61017', 'Reservoir cap',                       'BRAKE-HYD', 'BX', 24, 1),
 ('KB-61030', 'Brake line 450mm',                    'BRAKE-HYD', 'BX', 24, 1),
 ('KB-61044', 'Banjo bolt M10 (B spec)',             'BRAKE-HYD', 'BX', 24, 1),
 ('KB-62005', 'Parking cable, left',                 'BRAKE-PRK', 'BX', 10, 1),
 ('KB-62006', 'Parking cable, right',                'BRAKE-PRK', 'BX', 10, 1),
 ('KB-62110', 'Parking lever assembly',              'BRAKE-PRK', 'BX', 4,  1),
 ('KB-63001', 'Brake fluid DOT4 1L',                 'BRAKE-FLD', 'BX', 12, 1);

INSERT INTO lots VALUES
 -- Piston 54mm: the cross-plant shortage story (rev C required at plant A).
 ('L-2611-0412', 'KB-30588', 'REV-C', 15, 'R04-B12',  'MAIN',  '2026-11-02'),
 ('L-2611-0588', 'KB-30588', 'REV-C', 18, 'R04-B13',  'MAIN',  '2026-11-19'),
 ('L-2612-0031', 'KB-30588', 'REV-C', 10, 'AX-02-07', 'ANNEX', '2026-12-02'),
 ('L-2609-0177', 'KB-30588', 'REV-B', 22, 'R04-B10',  'MAIN',  '2026-09-08'),
 -- Caliper bracket: "300 units" on the shelf, but only the REV-B boxes are eligible for a rev B requirement.
 ('L-2605-0920', 'KB-30417', 'REV-A', 15, 'R02-B03',  'MAIN',  '2026-05-14'),
 ('L-2611-0233', 'KB-30417', 'REV-B', 10, 'R02-B04',  'MAIN',  '2026-11-11'),
 -- Piston seal: rev B on the shelf can replace rev A.
 ('L-2610-0702', 'KB-31102', 'REV-B', 20, 'R05-B01',  'MAIN',  '2026-10-21'),
 ('L-2611-0144', 'KB-30655', 'REV-A', 40, 'R07-B02',  'MAIN',  '2026-11-04'),
 ('L-2611-0145', 'KB-31940', 'REV-A', 30, 'R03-B08',  'MAIN',  '2026-11-04'),
 ('L-2610-0391', 'KB-40210', 'REV-A', 8,  'AX-01-01', 'ANNEX', '2026-10-09'),
 ('L-2611-0610', 'KB-30671', 'REV-A', 25, 'R07-B05',  'MAIN',  '2026-11-21'),
 ('L-2611-0611', 'KB-31215', 'REV-A', 35, 'R03-B11',  'MAIN',  '2026-11-21'),
 ('L-2610-0815', 'KB-31228', 'REV-B', 50, 'R07-B09',  'MAIN',  '2026-10-30'),
 ('L-2611-0702', 'KB-31150', 'REV-A', 28, 'R05-B06',  'MAIN',  '2026-11-24'),
 ('L-2610-0233', 'KB-52009', 'REV-A', 12, 'AX-03-02', 'ANNEX', '2026-10-05'),
 ('L-2611-0811', 'KB-31277', 'REV-A', 60, 'R07-B12',  'MAIN',  '2026-11-27'),
 ('L-2611-0901', 'KB-60114', 'REV-A', 14, 'R09-B01',  'MAIN',  '2026-11-28'),
 ('L-2610-0911', 'KB-60120', 'REV-A', 20, 'R09-B02',  'MAIN',  '2026-10-12'),
 ('L-2611-0930', 'KB-61002', 'REV-A', 9,  'R10-B04',  'MAIN',  '2026-11-30'),
 ('L-2611-0931', 'KB-61030', 'REV-A', 33, 'R10-B07',  'MAIN',  '2026-11-30'),
 ('L-2610-0950', 'KB-62110', 'REV-A', 6,  'AX-04-03', 'ANNEX', '2026-10-16'),
 ('L-2611-0960', 'KB-63001', 'REV-A', 45, 'R11-B01',  'MAIN',  '2026-11-25');

INSERT INTO reservations VALUES
 ('RS-88301', 'KB-30588', 'L-2611-0588', 3,  'SO-B-71520', '2026-12-09'),
 ('RS-88302', 'KB-31102', 'L-2610-0702', 4,  'SO-B-71533', '2026-12-10'),
 ('RS-88307', 'KB-30655', 'L-2611-0144', 12, 'MO-B-5061',  '2026-12-08');

INSERT INTO quality_holds VALUES
 ('QH-2612-004', 'L-2611-0412', 'Piston bore finish out of tolerance on incoming sample', '2026-12-07T09:30:00+08:00', 'qa-b2', NULL),
 ('QH-2612-002', 'L-2610-0391', 'Rotor runout check pending',                              '2026-12-03T15:10:00+08:00', 'qa-b1', NULL),
 ('QH-2611-019', 'L-2611-0233', 'Paperwork mismatch (resolved)',                           '2026-11-12T08:00:00+08:00', 'qa-b1',
  '2026-11-13T10:45:00+08:00');

INSERT INTO audit (at, who, what) VALUES
 ('2026-12-07T06:00:00+08:00', 'cycle-count', 'Daily cycle count posted for rack R04');
