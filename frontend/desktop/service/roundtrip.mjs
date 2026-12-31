import { PGlite } from '@electric-sql/pglite';
import { readFile, mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFileSync } from 'node:child_process';
import assert from 'node:assert/strict';
const folder = dirname(fileURLToPath(import.meta.url));
const python = process.env.POC_PYTHON || join(folder, '../../../.venv/bin/python');
const root = await mkdtemp(join(tmpdir(), 'maintenance-desktop-poc-'));
const db = new PGlite();
try {
  const seed = 'from pathlib import Path; from uuid import uuid4; from store import ExcelStore; import sys; s=ExcelStore(Path(sys.argv[1]),True); s.add_report(0,str(uuid4()),"Prueba preventiva","PREVENTIVE","-","Texto sintético"); s.add_report(1,str(uuid4()),"Prueba correctiva","CORRECTIVE","-","Texto sintético")';
  execFileSync(python, ['-c', seed, root], {cwd: folder});
  const data = JSON.parse(execFileSync(python, ['export_poc.py', root], {cwd: folder, encoding:'utf8'}));
  await db.exec(await readFile(join(folder, 'staging.sql'), 'utf8'));
  for (const table of ['maintenance_activities','maintenance_reports','report_versions']) {
    for (const row of data.tables[table]) {
      const columns = Object.keys(row);
      await db.query(`INSERT INTO ${table} (${columns.join(',')}) VALUES (${columns.map((_,i)=>`$${i+1}`).join(',')})`, Object.values(row));
    }
    const returned = (await db.query(`SELECT * FROM ${table}`)).rows;
    assert.equal(returned.length, data.tables[table].length);
    for (const original of data.tables[table]) {
      const copy = returned.find(x=>x.id===original.id);
      assert.ok(copy);
      for (const [key,value] of Object.entries(original)) {
        if (key.endsWith('_at')) assert.equal(new Date(copy[key]).toISOString(),new Date(value).toISOString());
        else assert.equal(copy[key],value);
      }
    }
  }
  const linked = await db.query('SELECT count(*)::int AS n FROM maintenance_activities a JOIN maintenance_reports r ON r.maintenance_activity_id=a.id JOIN report_versions v ON v.maintenance_report_id=r.id');
  assert.equal(linked.rows[0].n,2);
  let rejected=false;
  try { await db.query("UPDATE maintenance_reports SET maintenance_activity_id='00000000-0000-0000-0000-000000000000'"); }catch{rejected=true;}
  assert.ok(rejected);
  console.log('Excel → PostgreSQL PGlite: 2 activities, 2 reports, 2 versions; exact values and foreign keys verified.');
} finally { await db.close(); await rm(root,{recursive:true,force:true}); }
