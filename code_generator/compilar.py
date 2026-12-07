"""Coordina las fases del compilador (papel de main.c en TINY).

    fuente → léxico → sintáctico → semántico → (sin errores) → .tm  y  .ci

Igual que en TINY, el código sólo se genera si ninguna fase reportó errores
(la bandera Error permanece en FALSE).

Uso en terminal:
    python -m code_generator.compilar programa.txt
genera programa.tm y programa.ci junto al fuente.
"""

import os

from lexical_analyzer.lexical_analyzer import tokenize_with_lines
from syntactic_analyzer.parser import parse_tokens
from semantic_analyzer.semantic import analizar, formatear_errores
from code_generator.cgen import codeGen, ErrorGeneracion
from code_generator.intermedio import generarCodigoIntermedio


class ResultadoCompilacion:
    def __init__(self):
        self.lexicos = []        # [(mensaje, linea, columna)]
        self.sintacticos = []
        self.semanticos = []
        self.generacion = []     # [mensaje]
        self.ast = None
        self.semantico = None    # ResultadoSemantico
        self.emisor = None       # Emisor con el código TM
        self.codigo_tm = None    # texto del .tm
        self.codigo_ci = None    # texto del .ci

    @property
    def ok(self):
        return self.codigo_tm is not None

    def errores_formateados(self):
        lineas = formatear_errores(self.lexicos, 'LÉXICO')
        lineas += formatear_errores(self.sintacticos, 'SINTÁCTICO')
        lineas += formatear_errores(self.semanticos, 'SEMÁNTICO')
        lineas += [f"[ERROR GENERACIÓN] {m}" for m in self.generacion]
        return lineas


def compilar(fuente, nombre='programa'):
    r = ResultadoCompilacion()
    tokens = tokenize_with_lines(fuente)
    r.lexicos = [(f"token no reconocido «{val}»", ln, col)
                 for tipo, val, ln, col in tokens if tipo == 'ERROR']
    stream = [t for t in tokens if t[0] not in ('COMMENT', 'ERROR')]
    r.ast, r.sintacticos = parse_tokens(stream)
    r.semantico = analizar(r.ast)
    r.semanticos = r.semantico.errores
    if r.lexicos or r.sintacticos or r.semanticos:
        return r
    try:
        r.emisor = codeGen(r.semantico.arbol, r.semantico.tabla, nombre=nombre)
        r.codigo_tm = r.emisor.texto()
        r.codigo_ci = generarCodigoIntermedio(r.semantico.arbol)
    except (ErrorGeneracion, IndexError, StopIteration) as ex:
        r.generacion.append(str(ex) or ex.__class__.__name__)
        r.emisor = r.codigo_tm = r.codigo_ci = None
    return r


def rutas_salida(ruta_fuente):
    base, _ = os.path.splitext(ruta_fuente)
    return base + '.tm', base + '.ci'


def main():
    import sys
    sys.stdout.reconfigure(encoding='utf-8')
    if len(sys.argv) != 2:
        print("uso: python -m code_generator.compilar <programa.txt>")
        return 1
    ruta = sys.argv[1]
    with open(ruta, encoding='utf-8') as f:
        r = compilar(f.read(), os.path.basename(ruta))
    if not r.ok:
        for linea in r.errores_formateados():
            print(linea)
        print("No se generó código.")
        return 1
    ruta_tm, ruta_ci = rutas_salida(ruta)
    with open(ruta_tm, 'w', encoding='utf-8') as f:
        f.write(r.codigo_tm)
    with open(ruta_ci, 'w', encoding='utf-8') as f:
        f.write(r.codigo_ci)
    print(f"Código TM: {ruta_tm} ({len(r.emisor.instr)} instrucciones)")
    print(f"Código intermedio de tres direcciones: {ruta_ci}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
