// IdCon D3 driver for the Sun & Luo SubgraphMatching framework (SIGMOD 2020, MIT).
// One existence query with unary domains, answered by the framework's own pipeline:
// candidate generation (LDF: degree filter) intersected with the role domains, optional
// GQL global refinement ("propagation"), candidate-edge tables, RI order (query structure
// only, identical in every arm) and LFTJ enumeration stopped at the first embedding.
//   IdConDriver HOST serve   : load the host once, answer queries from stdin (resident)
//   IdConDriver HOST once    : load the host, answer one query from stdin, exit
// Query:  Q k m timeout_ms prop      then k lines 'F' | 'D n v1..vn', then m lines 'r s'
// Answer: STATUS total_us load_us filter_us table_us search_us cand_sum [y_0 .. y_k-1]
#include <chrono>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>
#include <unistd.h>
#include "graph/graph.h"
#include "matching/FilterVertices.h"
#include "matching/BuildTable.h"
#include "matching/GenerateQueryPlan.h"
#include "matching/EvaluateQuery.h"
#define INVALID_VERTEX_ID 100000000
using clk = std::chrono::steady_clock;
static long us(clk::time_point a, clk::time_point b) {
    return std::chrono::duration_cast<std::chrono::microseconds>(b - a).count();
}

static bool gqlRefine(const Graph *data, const Graph *query, ui **cand, ui *cnt) {
    ui qn = query->getVerticesCount(), dn = data->getVerticesCount();
    std::vector<std::vector<char>> validv(qn, std::vector<char>(dn, 0));
    bool **valid = new bool *[qn];
    for (ui i = 0; i < qn; ++i) {
        valid[i] = new bool[dn];
        memset(valid[i], 0, dn);
        for (ui j = 0; j < cnt[i]; ++j) valid[i][cand[i][j]] = true;
    }
    ui qmd = query->getGraphMaxDegree(), dmd = data->getGraphMaxDegree();
    int *lro = new int[qmd + 1], *lre = new int[(size_t)qmd * dmd], *lrm = new int[qmd];
    int *rlm = new int[dmd], *mv = new int[dmd + 1], *mq = new int[qn], *mp = new int[dmd + 1];
    for (ui l = 0; l < 2; ++l)                      // two rounds, as in FilterVertices::GQLFilter
        for (ui u = 0; u < qn; ++u)
            for (ui j = 0; j < cnt[u]; ++j) {
                ui v = cand[u][j];
                if (v == INVALID_VERTEX_ID) continue;
                if (!FilterVertices::verifyExactTwigIso(data, query, v, u, valid, lro, lre, lrm, rlm, mv, mq, mp)) {
                    cand[u][j] = INVALID_VERTEX_ID; valid[u][v] = false;
                }
            }
    FilterVertices::compactCandidates(cand, cnt, qn);
    for (ui i = 0; i < qn; ++i) delete[] valid[i];
    delete[] valid; delete[] lro; delete[] lre; delete[] lrm; delete[] rlm; delete[] mv; delete[] mq; delete[] mp;
    return FilterVertices::isCandidateSetValid(cand, cnt, qn);
}

static bool answer(Graph *data, long load_us) {
    std::string tag; ui k, m; long tms; int prop;
    if (!(std::cin >> tag >> k >> m >> tms >> prop)) return false;
    auto t0 = clk::now();
    EvaluateQuery::deadline_ = t0 + std::chrono::milliseconds(tms);
    ui dn = data->getVerticesCount();
    std::vector<std::vector<ui>> dom(k);
    std::vector<char> isfree(k, 0);
    for (ui r = 0; r < k; ++r) {
        std::string t; std::cin >> t;
        if (t == "F") { isfree[r] = 1; continue; }
        ui n; std::cin >> n; dom[r].resize(n);
        for (ui i = 0; i < n; ++i) std::cin >> dom[r][i];
    }
    std::vector<std::pair<ui, ui>> edges(m);
    std::vector<ui> deg(k, 0);
    for (ui i = 0; i < m; ++i) { std::cin >> edges[i].first >> edges[i].second; deg[edges[i].first]++; deg[edges[i].second]++; }
    // query graph through the framework's loader (all labels 0)
    char qpath[64]; snprintf(qpath, sizeof qpath, "/dev/shm/idcon_sm_q_%d.graph", (int)getpid());
    {
        std::ofstream q(qpath);
        q << "t " << k << " " << m << "\n";
        for (ui r = 0; r < k; ++r) q << "v " << r << " 0 " << deg[r] << "\n";
        for (auto &e : edges) q << "e " << e.first << " " << e.second << "\n";
    }
    Graph query(true);
    query.loadGraphFromFile(qpath);
    unlink(qpath);
    // candidates: LDF (degree filter; one label) intersected with the role domains
    ui **cand = nullptr, *cnt = nullptr;
    bool ok = FilterVertices::LDFFilter(data, &query, cand, cnt);
    std::vector<char> mark(dn, 0);
    for (ui r = 0; r < k && ok; ++r) {
        if (isfree[r]) continue;
        for (ui v : dom[r]) if (v < dn) mark[v] = 1;
        ui w = 0;
        for (ui j = 0; j < cnt[r]; ++j) if (mark[cand[r][j]]) cand[r][w++] = cand[r][j];
        cnt[r] = w;
        for (ui v : dom[r]) if (v < dn) mark[v] = 0;
        if (w == 0) ok = false;
    }
    if (ok && prop) ok = gqlRefine(data, &query, cand, cnt);
    auto t1 = clk::now();
    long csum = 0;
    for (ui r = 0; r < k; ++r) csum += cnt ? cnt[r] : 0;
    std::string status; long tab = 0, sea = 0; std::vector<ui> y;
    if (!ok) status = "UNSAT";
    else if (clk::now() > EvaluateQuery::deadline_) status = "TIMEOUT";
    else {
        FilterVertices::sortCandidates(cand, cnt, k);
        Edges ***em = new Edges **[k];
        for (ui i = 0; i < k; ++i) { em[i] = new Edges *[k]; for (ui j = 0; j < k; ++j) em[i][j] = nullptr; }
        BuildTable::buildTables(data, &query, cand, cnt, em);
        auto t2 = clk::now(); tab = us(t1, t2);
        ui *order = nullptr, *pivot = nullptr;
        GenerateQueryPlan::generateRIQueryPlan(data, &query, order, pivot);
        size_t calls = 0;
        size_t found = 0;
        if (clk::now() > EvaluateQuery::deadline_) EvaluateQuery::timed_out_ = true;
        else found = EvaluateQuery::LFTJ(data, &query, em, cand, cnt, order, 1, calls);
        sea = us(t2, clk::now());
        if (found >= 1) { status = "SAT"; y = EvaluateQuery::found_; }
        else status = EvaluateQuery::timed_out_ ? "TIMEOUT" : "UNSAT";
        for (ui i = 0; i < k; ++i) { for (ui j = 0; j < k; ++j) delete em[i][j]; delete[] em[i]; }
        delete[] em; delete[] order; delete[] pivot;
    }
    if (cand) { for (ui r = 0; r < k; ++r) delete[] cand[r]; delete[] cand; delete[] cnt; }
    std::ostringstream o;
    o << status << " " << us(t0, clk::now()) << " " << load_us << " " << us(t0, t1) << " " << tab << " " << sea << " " << csum;
    for (ui v : y) o << " " << v;
    std::cout << o.str() << std::endl;
    return true;
}

int main(int argc, char **argv) {
    if (argc < 3) { std::cerr << "usage: IdConDriver HOST serve|once\n"; return 2; }
    auto t = clk::now();
    Graph data(true);
    data.loadGraphFromFile(argv[1]);
    long load = us(t, clk::now());
    std::ios::sync_with_stdio(false);
    if (std::string(argv[2]) == "serve") {
        std::cout << "READY " << load << std::endl;
        while (answer(&data, 0)) {}
    } else {
        answer(&data, load);
    }
    return 0;
}
