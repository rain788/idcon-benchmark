"""Build third_party/build/lad2025_timed/lad2025: the adapted LAD2025 sources plus three wall-clock
timestamps (D6, design_d6.json).  The only change is a line
    IDCON_PHASES load_us=<graphs and constraints read> init_us=<domains initialised and filtered> search_us=<search>
printed just before LAD's own statistics line; the search itself is untouched.
"""
import shutil, subprocess
from pathlib import Path
SRC = Path(__file__).resolve().parent
DST = SRC.parent / 'build/lad2025_timed'
DST.mkdir(parents=True, exist_ok=True)
for f in SRC.glob('*.c'):
    shutil.copy(f, DST / f.name)
m = (DST / 'main.c').read_text()
m = m.replace('void printStats(bool timeout){',
 'static struct timeval idcon_t0, idcon_t1, idcon_t2; static int idcon_s1 = 0, idcon_s2 = 0;\n'
 'static long idcon_us(struct timeval a, struct timeval b){ return (b.tv_sec-a.tv_sec)*1000000L+(b.tv_usec-a.tv_usec); }\n'
 'void printStats(bool timeout){\n'
 '    { struct timeval t3; gettimeofday(&t3, NULL);\n'
 '      struct timeval a = idcon_s1 ? idcon_t1 : t3, b = idcon_s2 ? idcon_t2 : t3;\n'
 '      printf("IDCON_PHASES load_us=%ld init_us=%ld search_us=%ld\\n", idcon_us(idcon_t0, a), idcon_us(a, b), idcon_us(b, t3)); }', 1)
m = m.replace('int main(int argc, char* argv[]){', 'int main(int argc, char* argv[]){\n    gettimeofday(&idcon_t0, NULL);', 1)
m = m.replace('    loadExternalConstraints();', '    loadExternalConstraints();\n    gettimeofday(&idcon_t1, NULL); idcon_s1 = 1;', 1)
m = m.replace('\t// Solve', '\tgettimeofday(&idcon_t2, NULL); idcon_s2 = 1;\n\t// Solve', 1)
(DST / 'main.c').write_text(m)
subprocess.run(['gcc', '-O3', '-Wall', '-fstrict-aliasing', '-std=c99', 'main.c', '-o', 'lad2025'], cwd=DST, check=True)
print('built', DST / 'lad2025')
