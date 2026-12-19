"""Companion to graphdb_d6. Does not modify archived source or records."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
import graphdb_d6 as legacy

BASE_SQL = legacy.duck_sql

def order_for(k,edges,domains):
    neighbors=[set() for _ in range(k)]
    for a,b,_,_ in edges:
        neighbors[a].add(b)
        neighbors[b].add(a)
    left=set(range(k))
    bound=[]
    while left:
        eligible=[r for r in left if neighbors[r].intersection(bound)] or left
        r=min(eligible,key=lambda i:(len(domains[i]) if domains.get(i) is not None else 10**12,i))
        left.remove(r)
        bound.append(r)
    return bound

def sql(identity,domains,hits,form,con):
    if form!='seeded':
        return BASE_SQL(identity,domains,hits,form,con)
    k=identity['role_count']
    edges=identity['role_edges']
    order=order_for(k,edges,domains)
    adjacent={(min(a,b),max(a,b)) for a,b,_,_ in edges}
    unequal=set(legacy._pairs(k,adjacent,domains,'seeded'))
    def vals(expr,name,values):
        if not values:
            return 'FALSE'
        if len(values)==1:
            return f'{expr} = {int(values[0])}'
        con.execute(f'CREATE OR REPLACE TEMP TABLE {name} AS SELECT unnest(?::BIGINT[]) AS v',
                    [list(map(int,values))])
        return f'{expr} IN (SELECT v FROM {name})'
    clauses=[]
    for i,r in enumerate(order):
        bound=order[:i]
        cond=[]
        sources=([f'step{i-1} p'] if i else [])+['E n']
        cols={s:f'p.r{s}' for s in bound}
        cols[r]='n.id'
        if domains.get(r) is not None:
            cond.append(vals('n.id',f'dom{r}',domains[r]))
        for s in bound:
            if (min(s,r),max(s,r)) in unequal:
                cond.append(f'n.id <> p.r{s}')
        for j,(a,b,length,_) in enumerate(edges):
            if r not in (a,b): continue
            s=b if a==r else a
            if s not in bound: continue
            sources.append(f'L l{j}')
            cond.extend([f'l{j}.a = p.r{s}',f'l{j}.b = n.id'])
            if length is not None:
                sources.append(f'E v{j}')
                cond.append(f'v{j}.id = p.r{s}')
                sq=' + '.join(f'(n.{u}-v{j}.{u})*(n.{u}-v{j}.{u})' for u in 'xyz')
                cond.append(f"abs(sqrt({sq}) - {float(length)!r}) < {float(identity['length_tolerance'])!r}")
        if i==k-1 and hits:
            cond.append('('+' OR '.join(vals(cols[s],f'hit{s}',d) for s,d in sorted(hits.items()))+')')
        projection=', '.join(f'{cols[s]} AS r{s}' for s in sorted(cols))
        query=f"SELECT {projection} FROM "+', '.join(sources)
        if cond: query+=' WHERE '+' AND '.join(cond)
        if i<k-1:
            clauses.append(f'step{i} AS MATERIALIZED ({query})')
    return ('WITH '+', '.join(clauses)+' ' if clauses else '')+query+' LIMIT 1'

def enable():
    # The existing Neo4j driver already dispatches the seeded Cypher form.
    # DuckDB child processes inherit this binding via the existing Linux fork server.
    legacy.duck_sql=sql
    def no_global_restart():
        if legacy.Neo4j.zombies:
            raise RuntimeError('Abandoned query. Stop this batch and restart only the dedicated benchmark server.')
    legacy.neo4j_restart_if_needed=no_global_restart

