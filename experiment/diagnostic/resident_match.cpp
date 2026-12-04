// Resident-graph pattern matcher for the IdCon execution-path diagnostic (v1.3).
//
// A database-style control: the host graph is read ONCE into a CSR adjacency index and
// kept in memory; each query only ships the pattern, its role domains and a time limit.
// The query is an existential subgraph query with unary domains (non-induced,
// injective), i.e. exactly one query of the two-query reduction of the paper.
//
// Plan: roles are ordered greedily (first the role with the smallest domain, then always
// the unplaced role with most edges to placed roles, ties by smaller domain), the usual
// left-deep "expand along an edge, then filter" plan of graph query engines.  A role with
// a placed neighbour p takes its candidates from the adjacency list of the entity at p
// (index lookup) and keeps those in its domain bitmap that are adjacent to the entities
// at its other placed neighbours (binary search in sorted adjacency) and unused.
//
// Protocol (stdin/stdout, one query at a time):
//   Q k e timeout_ms
//   then k lines:  "D c u1 .. uc"   explicit domain   |  "F d"  every entity of degree >= d
//   then e lines:  "r s"            pattern edge
// answer:  "SAT <micros> <u_0> .. <u_{k-1}>"  |  "UNSAT <micros>"  |  "TIMEOUT <micros>"
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <iostream>
#include <string>
#include <vector>
using namespace std;
using Clock = chrono::steady_clock;

static int n;
static vector<int> off, adj, deg;

static bool adjacent(int u, int v) {
    const int *b = adj.data() + off[u], *e = adj.data() + off[u + 1];
    return binary_search(b, e, v);
}

struct Query {
    int k;
    vector<vector<char>> in;      // domain bitmaps
    vector<int> dsize;
    vector<vector<int>> qadj;     // pattern adjacency
    vector<int> order, parent;    // plan
    vector<vector<int>> checks;   // placed neighbours to verify (excluding parent)
    vector<int> map;
    vector<char> used;
    Clock::time_point deadline;
    long long steps = 0;
    bool timeout = false;
};

static bool dfs(Query &q, int i) {
    if (i == q.k) return true;
    if ((++q.steps & 1023) == 0 && Clock::now() > q.deadline) { q.timeout = true; return false; }
    int r = q.order[i];
    auto try_u = [&](int u) -> bool {
        if (q.used[u] || !q.in[r][u]) return false;
        for (int s : q.checks[i]) if (!adjacent(u, q.map[s])) return false;
        q.map[r] = u; q.used[u] = 1;
        bool ok = dfs(q, i + 1);
        q.used[u] = 0;
        return ok;
    };
    if (q.parent[i] >= 0) {
        int pu = q.map[q.parent[i]];
        for (int j = off[pu]; j < off[pu + 1]; ++j) {
            if (try_u(adj[j])) return true;
            if (q.timeout) return false;
        }
    } else {
        for (int u = 0; u < n; ++u) {
            if (try_u(u)) return true;
            if (q.timeout) return false;
        }
    }
    return false;
}

int main(int argc, char **argv) {
    ios::sync_with_stdio(false);
    if (argc < 2) { fprintf(stderr, "usage: resident_match host.txt\n"); return 2; }
    FILE *f = fopen(argv[1], "r");
    int m; if (fscanf(f, "%d %d", &n, &m) != 2) return 2;
    vector<pair<int,int>> es(m);
    deg.assign(n, 0);
    for (auto &e : es) { if (fscanf(f, "%d %d", &e.first, &e.second) != 2) return 2; deg[e.first]++; deg[e.second]++; }
    fclose(f);
    off.assign(n + 1, 0);
    for (int u = 0; u < n; ++u) off[u + 1] = off[u] + deg[u];
    adj.assign(off[n], 0);
    vector<int> pos(off.begin(), off.end() - 1);
    for (auto &e : es) { adj[pos[e.first]++] = e.second; adj[pos[e.second]++] = e.first; }
    for (int u = 0; u < n; ++u) sort(adj.begin() + off[u], adj.begin() + off[u + 1]);
    cout << "READY " << n << " " << m << endl;
    string tag;
    while (cin >> tag) {
        if (tag != "Q") break;
        Query q; int e; long long tms;
        cin >> q.k >> e >> tms;
        auto t0 = Clock::now();
        q.deadline = t0 + chrono::milliseconds(tms);
        q.in.assign(q.k, vector<char>(n, 0)); q.dsize.assign(q.k, 0); q.qadj.assign(q.k, {});
        for (int r = 0; r < q.k; ++r) {
            string kind; cin >> kind;
            if (kind == "D") { int c; cin >> c; for (int j = 0; j < c; ++j) { int u; cin >> u; q.in[r][u] = 1; } }
            else { int d; cin >> d; for (int u = 0; u < n; ++u) if (deg[u] >= d) q.in[r][u] = 1; }
        }
        for (int j = 0; j < e; ++j) { int r, s; cin >> r >> s; q.qadj[r].push_back(s); q.qadj[s].push_back(r); }
        for (int r = 0; r < q.k; ++r) {          // degree filter, then domain sizes
            int need = q.qadj[r].size(), c = 0;
            for (int u = 0; u < n; ++u) { if (q.in[r][u] && deg[u] < need) q.in[r][u] = 0; c += q.in[r][u]; }
            q.dsize[r] = c;
        }
        bool empty = false; for (int r = 0; r < q.k; ++r) empty |= q.dsize[r] == 0;
        // plan
        vector<char> placed(q.k, 0);
        for (int i = 0; i < q.k; ++i) {
            int best = -1, bconn = -1;
            for (int r = 0; r < q.k; ++r) if (!placed[r]) {
                int conn = 0; for (int s : q.qadj[r]) conn += placed[s];
                if (conn > bconn || (conn == bconn && q.dsize[r] < q.dsize[best])) { best = r; bconn = conn; }
            }
            placed[best] = 1; q.order.push_back(best);
            int par = -1; vector<int> chk;
            for (int s : q.qadj[best]) if (placed[s] && s != best) {
                // parent: the placed neighbour whose entity tends to have the fewest neighbours is unknown
                // before execution; take the first placed one, verify the rest.
                if (par < 0) par = s; else chk.push_back(s);
            }
            q.parent.push_back(par); q.checks.push_back(chk);
        }
        q.map.assign(q.k, -1); q.used.assign(n, 0);
        bool found = !empty && dfs(q, 0);
        long long us = chrono::duration_cast<chrono::microseconds>(Clock::now() - t0).count();
        if (found) { cout << "SAT " << us; for (int r = 0; r < q.k; ++r) cout << " " << q.map[r]; cout << endl; }
        else if (q.timeout) cout << "TIMEOUT " << us << endl;
        else cout << "UNSAT " << us << endl;
    }
    return 0;
}
