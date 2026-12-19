"""Preloaded target arms for paired_run.py. No modification of archived LAD sources."""
from pathlib import Path
import re
import selectors
import subprocess
import tempfile
import time
from unittest.mock import patch

import networkx as nx
import d6 as d
import lad_baseline as lad

# Only the target is shared. Each child runs the timed LAD main with fresh solver globals,
# the same pattern, fixed universal root, domain constraints and native filtering.
FORK_SERVER = r"""
#include <sys/wait.h>
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    Gt = createGraph(argv[1]);
    puts("READY");
    fflush(stdout);
    char pattern[1024], constraints[1024];
    while (scanf("%1023s %1023s", pattern, constraints) == 2) {
        pid_t pid = fork();
        if (pid < 0) return 3;
        if (pid == 0) {
            setenv("EG_LAD_CONSTRAINTS", constraints, 1);
            char *args[] = {"lad2025", "-p", pattern, "-t", argv[1], "-v", "-s", "3600", NULL};
            return lad_main(8, args);
        }
        int status;
        if (waitpid(pid, &status, 0) != pid) return 4;
        printf("DONE %d\n", status);
        fflush(stdout);
    }
    return 0;
}
"""


def build_server(work):
    src = d.LAD_TIMED.parent
    original = (src / 'main.c').read_text()
    assert original.count('Gt = createGraph(fileNameGt);') == 1
    body = original.replace('Gt = createGraph(fileNameGt);', '/* inherited rooted host */')
    body = body.replace('int main(', 'int lad_main(')
    (work / 'server.c').write_text(body + FORK_SERVER)
    subprocess.run(['gcc', '-D_POSIX_C_SOURCE=200809L', '-O3', '-fstrict-aliasing', '-std=c99',
                    '-I', str(src), str(work / 'server.c'), '-o', str(work / 'server')], check=True)


class Host:
    def __init__(self, method, ident):
        self.method = method
        self.n = len(ident['candidate_xyz'])
        self.temp = tempfile.TemporaryDirectory(prefix='idcon_resident_')
        self.work = Path(self.temp.name)
        if method == 'lad_resident':
            build_server(self.work)
        start = time.perf_counter()
        if method == 'lad_resident':
            g, _, _ = lad.graph_data(ident)
            g.add_edges_from((self.n, u) for u in range(self.n))
            lad.write_graph(self.work / 'target', g)
            self.proc = subprocess.Popen([str(self.work / 'server'), str(self.work / 'target')],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
                                         start_new_session=True)
            assert self.proc.stdout.readline() == b'READY\n'
        else:
            a = d.ablation
            a.BUDGET = 2.0
            self.path = a.host_file(ident, d.g6.kb.host_key(ident))
            self.cache = {self.path: a.Resident(self.path)}
            self.proc = self.cache[self.path].p
        self.setup = time.perf_counter() - start

    def close(self):
        if self.proc.poll() is None:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        self.temp.cleanup()

    def ask(self, ident, tables, base, restrictions, end, binary):
        lad.guard(end)
        m = ident['role_count']
        q = nx.Graph()
        q.add_nodes_from(range(m + 1))
        q.add_edges_from((a, b) for a, b, _, _ in ident['role_edges'])
        q.add_edges_from((m, r) for r in range(m))
        doms = {int(k): set(v) for k, v in ident['role_domains'].items()}
        for r, values in restrictions.items():
            doms[r] = doms.get(r, set(range(self.n))).intersection(values)
        lines = [f'{m + 1} {self.n + 1}']
        for r in range(m):
            values = sorted(doms[r]) if r in doms else range(self.n)
            if not values:
                return None
            lines.append(' '.join(map(str, [len(values), *values])))
        lines.extend([f'1 {self.n}', '0'])
        pattern = self.work / 'pattern'
        constraints = self.work / 'constraints'
        lad.write_graph(pattern, q)
        constraints.write_text('\n'.join(lines) + '\n')
        lad.guard(end)
        start = time.perf_counter()
        self.proc.stdin.write(f'{pattern} {constraints}\n'.encode())
        result = bytearray()
        with selectors.DefaultSelector() as events:
            events.register(self.proc.stdout, selectors.EVENT_READ)
            while not re.search(rb'DONE \d+\n$', result):
                if not events.select(max(0, end - time.perf_counter())):
                    import os, signal
                    os.killpg(self.proc.pid, signal.SIGKILL)
                    self.proc.wait()
                    raise lad.Deadline()
                chunk = self.proc.stdout.read(8192)
                if not chunk:
                    raise RuntimeError('LAD fork server stopped')
                result.extend(chunk)
        d.sm.CUR['proc'].append(time.perf_counter() - start)
        output = result.decode()
        if not output.endswith('DONE 0\n') or 'Run completed:' not in output:
            raise RuntimeError(output[-400:])
        phases = re.search(r'IDCON_PHASES load_us=(\d+) init_us=(\d+) search_us=(\d+)', output)
        d.CUR['engine'].append(dict(zip(('load_us', 'init_us', 'search_us'), map(int, phases.groups()))))
        lad.guard(end)
        if 'Run completed: 0 solutions;' in output:
            return None
        solution = re.search(r'^Solution 1: (.*)$', output, re.M)
        mapping = {int(r): int(u) for r, u in re.findall(r'(\d+)=(\d+)', solution[1])}
        assert mapping[m] == self.n
        y = [mapping[r] for r in range(m)]
        return dict(mapping=y, state=lad.rank_of(y, tables, base))

    def call(self, ident, tables, base):
        assert not ident.get('registered_positions') and all(e[2] is None for e in ident['role_edges'])
        assert self.proc.poll() is None
        load, self.setup = self.setup, None
        if self.method == 'lad_resident':
            with patch.object(lad, 'ask', self.ask):
                d.sm._wrap(lad, 'ask')
                ans, elapsed, qs, proc, _, engine = d.call('lad_state', ident, tables, base, 2.0)
            if ans.get('reason') == 'runtime_error':
                raise RuntimeError(ans.get('detail'))
            return ans, elapsed, qs, proc, load, engine
        label, elapsed, qs, maps = d.ablation.diagnose(ident, tables, base, 'resident', 1, self.path, self.cache)
        ok = label != 'NO_ANSWER'
        ans = dict(label=label, certificate=ok, reason='completed' if ok else 'budget', mappings=maps)
        return ans, elapsed, qs, [], load, qs
