-- Staging only. These are subsets of the actual schema, not production migrations.
CREATE TEMP TABLE maintenance_activities (
 id uuid PRIMARY KEY, activity_type varchar(30) NOT NULL, status varchar(30) NOT NULL,
 title varchar(280) NOT NULL, internal_code varchar(100) NOT NULL UNIQUE,
 sap_order varchar(120), created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL
);
CREATE TEMP TABLE maintenance_reports (
 id uuid PRIMARY KEY, maintenance_activity_id uuid NOT NULL REFERENCES maintenance_activities(id),
 report_kind varchar(40) NOT NULL, report_number integer NOT NULL, status varchar(30) NOT NULL,
 created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL,
 UNIQUE (maintenance_activity_id, report_kind, report_number)
);
CREATE TEMP TABLE report_versions (
 id uuid PRIMARY KEY, maintenance_report_id uuid NOT NULL REFERENCES maintenance_reports(id),
 version_number integer NOT NULL CHECK (version_number >= 1), document_status varchar(30) NOT NULL,
 summary text, created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL,
 UNIQUE (maintenance_report_id, version_number)
);
