"""Build and serve the Neo4j store of D6 (design record: results/pvldb/design_d6.json).

Every IdCon host becomes the node label H<host key> (graphdb_d6.neo4j_label) with properties
id, x, y, z and undirected L relationships (stored once, matched in both directions).  The store is
written offline by neo4j-admin import, then the server is started and one index on (label, id)
is created per host and brought online before any timed run.

    python neo4j_store.py build      # CSV files + neo4j-admin import
    python neo4j_store.py start      # start the server, set indexes, wait until online
    python neo4j_store.py stop
Neo4j Community 5 (NEO4J_HOME), Java 21 (JAVA_HOME); heap 4 GB, page cache 4 GB.
"""
import json, os, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / 'src'))
import d6                                         # noqa: E402
import graphdb_d6 as g6                           # noqa: E402
from external_ifc import load_identity            # noqa: E402

HOME = Path(os.environ['NEO4J_HOME'])
WORK = Path(os.environ.get('IDCON_NEO4J_WORK', HOME / 'idcon_import'))


def hosts():
    seen = {}
    for rec in d6.tasks():
        h = d6.host_of(rec)
        if h in seen:
            continue
        ident = load_identity(rec['identity_file'])
        seen[h] = g6.neo4j_label(ident), ident
    out = {}
    for h, (lab, ident) in seen.items():
        out.setdefault(lab, ident)
    return out


def conf():
    c = HOME / 'conf/neo4j.conf'
    want = {'server.memory.heap.initial_size': '4g', 'server.memory.heap.max_size': '4g',
            'server.memory.pagecache.size': '4g', 'server.default_listen_address': '127.0.0.1',
            'db.transaction.timeout': '0', 'server.bolt.listen_address': '127.0.0.1:7687',
            'server.http.enabled': 'false', 'server.https.enabled': 'false'}
    lines = [l for l in c.read_text().splitlines()
             if not any(l.strip().lstrip('#').strip().startswith(k + '=') for k in list(want) + ['dbms.transaction.timeout'])]
    c.write_text('\n'.join(lines + ['# IdCon D6'] + [f'{k}={v}' for k, v in want.items()]) + '\n')


def build():
    WORK.mkdir(parents=True, exist_ok=True)
    hs = hosts()
    with (WORK / 'nodes.csv').open('w') as nf, (WORK / 'rels.csv').open('w') as ef:
        nf.write('nid:ID,id:long,x:double,y:double,z:double,:LABEL\n')
        ef.write(':START_ID,:END_ID,:TYPE\n')
        for lab, ident in sorted(hs.items()):
            for i, p in enumerate(ident['candidate_xyz']):
                nf.write(f'{lab}_{i},{i},{p[0]!r},{p[1]!r},{p[2]!r},{lab}\n')
            for a, b in sorted({(min(a, b), max(a, b)) for a, b in ident['candidate_edges'] if a != b}):
                ef.write(f'{lab}_{a},{lab}_{b},L\n')
    (WORK / 'labels.json').write_text(json.dumps(sorted(hs)))
    conf()
    subprocess.run([str(HOME / 'bin/neo4j-admin'), 'dbms', 'set-initial-password', g6.NEO4J_AUTH[1]], check=False)
    subprocess.run([str(HOME / 'bin/neo4j-admin'), 'database', 'import', 'full', 'neo4j', '--overwrite-destination=true',
                    f'--nodes={WORK / "nodes.csv"}', f'--relationships={WORK / "rels.csv"}'], check=True)
    print('labels', len(hs))


def start():
    subprocess.run([str(HOME / 'bin/neo4j'), 'start'], check=True)
    for _ in range(120):
        try:
            with g6.Neo4j.get().session(database='neo4j') as s:
                s.run('RETURN 1').single()
            break
        except Exception:
            time.sleep(2)
    labels = json.loads((WORK / 'labels.json').read_text())
    with g6.Neo4j.get().session(database='neo4j') as s:
        for lab in labels:
            s.run(f'CREATE INDEX idx_{lab} IF NOT EXISTS FOR (n:{lab}) ON (n.id)').consume()
        s.run('CALL db.awaitIndexes(600)').consume()
        for lab in labels:                      # warm the page cache (outside every timed run)
            s.run(f'MATCH (n:{lab})-[r]-() RETURN count(r)').consume()
        n = s.run('MATCH (n) RETURN count(n) AS c').single()['c']
        m = s.run('MATCH ()-[r]->() RETURN count(r) AS c').single()['c']
    print('online', len(labels), 'labels', n, 'nodes', m, 'relationships')
    assert n > 0 and m > 0, 'empty Neo4j store'


def stop():
    subprocess.run([str(HOME / 'bin/neo4j'), 'stop'], check=False)


if __name__ == '__main__':
    {'build': build, 'start': start, 'stop': stop}[sys.argv[1]]()
