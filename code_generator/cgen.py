"""Generador de código para la máquina TM (equivalente a cgen.c / cgen.h de
TINY, Louden).

Recibe el ÁRBOL ANOTADO que produce el analizador semántico (NodoSem, con el
atributo `dtype` en cada expresión) y la tabla de símbolos (dirección de cada
variable). Recorre el árbol y emite instrucciones TM con las funciones de
code.py (emitRO, emitRM, emitSkip, emitBackup, emitRestore, emitRM_Abs).

Correspondencia entre los nodos de TINY y los del proyecto
──────────────────────────────────────────────────────────
  TINY (globals.h)        Proyecto (parser.py / semantic.py)
  StmtK  AssignK          'asignacion'      hijos: id, expresión
         ReadK            'cin'             hijo:  id
         WriteK           'cout'            hijos: cadenas y expresiones
         IfK              'if'              hijos: condición, 'entonces', ['else']
         RepeatK          'do_until'        hijos: 'cuerpo', condición
         —                'do_while'        hijos: 'cuerpo', condición
         —                'while'           hijos: condición, 'cuerpo'
         —                'incremento'      hijo:  id   (valor ++ / --)
         —                'declaracion_variable'  (no genera código)
  ExpK   ConstK           'numero', 'bool'
         IdK              'id'
         OpK              'operador', 'operador_unario'
  sibling                 lista de hijos del nodo bloque
  attr.name / val / op    value  (lexema)
  st_lookup(name)         tabla.buscar(name).direccion

Operadores que TM no tiene como instrucción y se traducen a una secuencia:
  %        a % b = a - (a / b) * b               (DIV, MUL, SUB)
  ^        ciclo de multiplicaciones (exponente entero)
  && ||    evaluación en cortocircuito con saltos condicionales
  !        salto JEQ que deja 1 o 0
  < <= > >= == !=   SUB + salto condicional (igual que TINY con < y =)

Extensiones de la TM del proyecto (el lenguaje tiene float y cadenas):
  DIVF r,s,t   división real (DIV es la división entera truncada de C)
  INF  r       lee un número real (IN lee un entero)
  OUTC r       imprime el carácter cuyo código está en reg[r]
  LDC  r,d(s)  acepta una constante real en d, p. ej. LDC 0,3.1416(0)
Un programa sólo con int y sin cadenas genera únicamente instrucciones de la
TM original.
"""

from code_generator.code import Emisor, pc, mp, gp, ac, ac1, aux1, aux2, aux3

SALTO_REL = {'<': 'JLT', '<=': 'JLE', '>': 'JGT', '>=': 'JGE',
             '==': 'JEQ', '!=': 'JNE'}
ARIT = {'+': 'ADD', '-': 'SUB', '*': 'MUL'}


class ErrorGeneracion(Exception):
    """Construcción del árbol que el generador no sabe traducir."""


def _hijos(n):
    return [c for c in n.children if c.type != 'error']


def texto_cadena(lexema):
    """Contenido de un literal de cadena: sin comillas y con escapes \\n \\t."""
    s = lexema
    if len(s) >= 2 and s[0] == s[-1] and s[0] in '"\'':
        s = s[1:-1]
    return (s.replace('\\n', '\n').replace('\\t', '\t')
             .replace('\\"', '"').replace('\\\\', '\\'))


class GeneradorTM:
    def __init__(self, tabla, trace=True):
        self.tabla = tabla
        self.e = Emisor(trace)
        self.tmpOffset = 0          # siguiente temporal libre: tmpOffset(mp)

    # ── Utilidades ──────────────────────────────────────────────────────────
    def _dir(self, ident):
        sim = self.tabla.buscar(ident.value)          # st_lookup
        if sim is None:
            raise ErrorGeneracion(f"Línea {ident.line}: '{ident.value}' no está en la "
                                  f"tabla de símbolos")
        return sim

    def _push(self, comentario):
        self.e.emitRM('ST', ac, self.tmpOffset, mp, comentario)
        self.tmpOffset -= 1

    def _pop(self, reg, comentario):
        self.tmpOffset += 1
        self.e.emitRM('LD', reg, self.tmpOffset, mp, comentario)

    # ── Entrada ─────────────────────────────────────────────────────────────
    def generar(self, arbol, nombre='programa'):
        e = self.e
        e.encabezado = ["Compilación a código TM",
                        f"Archivo: {nombre}",
                        "Variables (dirección relativa a gp = reg 5):"]
        for s in self.tabla.simbolos():
            e.encabezado.append(f"   {s.nombre:<12s} {s.tipo:<6s} {s.direccion}(5)")
        e.emitComment("Preludio estándar:")
        e.emitRM('LD', mp, 0, ac, "cargar la dirección máxima desde la localidad 0")
        e.emitRM('ST', ac, 0, ac, "limpiar la localidad 0")
        e.emitComment("Fin del preludio estándar.")
        self.cGen(arbol)
        e.emitComment("Fin de la ejecución.")
        e.emitRO('HALT', 0, 0, 0, "")
        return e

    def cGen(self, nodo):
        """Recorre una lista de sentencias (equivale a seguir los sibling)."""
        if nodo is None:
            return
        if nodo.type in ('programa', 'entonces', 'else', 'cuerpo'):
            for h in _hijos(nodo):
                self.genStmt(h)
        else:
            self.genStmt(nodo)

    # ── Sentencias ──────────────────────────────────────────────────────────
    def genStmt(self, t):
        e = self.e
        tipo = t.type
        hijos = _hijos(t)

        if tipo == 'declaracion_variable':
            nombres = ', '.join(h.value for h in hijos if h.type == 'id')
            e.emitComment(f"L{t.line}: declaración {t.value} {nombres} (sin código)")

        elif tipo == 'asignacion':
            ident, expr = hijos[0], hijos[1]
            sim = self._dir(ident)
            e.emitComment(f"-> asignación  L{t.line}: {ident.value} = ...")
            self.genExp(expr)
            if sim.tipo == 'float' and expr.dtype == 'int':
                # La variable float debe guardar un real (se imprime 5.0, no 5)
                e.emitRM('LDC', ac1, 1.0, 0, "int → float: 1.0")
                e.emitRO('MUL', ac, ac, ac1, "int → float")
            e.emitRM('ST', ac, sim.direccion, gp, f"asignación: guardar en {ident.value}")
            e.emitComment("<- asignación")

        elif tipo == 'incremento':
            ident = hijos[0]
            sim = self._dir(ident)
            delta = 1 if t.value == '++' else -1
            e.emitComment(f"-> incremento  L{t.line}: {ident.value}{t.value}")
            e.emitRM('LD', ac, sim.direccion, gp, f"cargar {ident.value}")
            e.emitRM('LDA', ac, delta, ac, f"{ident.value} {'+' if delta > 0 else '-'} 1")
            e.emitRM('ST', ac, sim.direccion, gp, f"guardar {ident.value}")
            e.emitComment("<- incremento")

        elif tipo == 'cin':
            ident = hijos[0]
            sim = self._dir(ident)
            e.emitComment(f"-> cin  L{t.line}: {ident.value}")
            if sim.tipo == 'float':
                e.emitRO('INF', ac, 0, 0, f"leer valor real para {ident.value}")
            else:
                e.emitRO('IN', ac, 0, 0, f"leer valor entero para {ident.value}")
            e.emitRM('ST', ac, sim.direccion, gp, f"cin: guardar en {ident.value}")
            e.emitComment("<- cin")

        elif tipo == 'cout':
            e.emitComment(f"-> cout  L{t.line}")
            for parte in hijos:
                if parte.type == 'cadena':
                    texto = texto_cadena(parte.value)
                    e.emitComment(f"cout: cadena {parte.value}")
                    for ch in texto:
                        e.emitRM('LDC', ac, ord(ch), 0, f"carácter {ch!r}")
                        e.emitRO('OUTC', ac, 0, 0, "imprimir carácter")
                else:
                    self.genExp(parte)
                    e.emitRO('OUT', ac, 0, 0, "cout: imprimir valor")
            e.emitRM('LDC', ac, 10, 0, "salto de línea")
            e.emitRO('OUTC', ac, 0, 0, "fin de cout")
            e.emitComment("<- cout")

        elif tipo == 'if':
            cond = next(h for h in hijos if h.type not in ('entonces', 'else'))
            entonces = next((h for h in hijos if h.type == 'entonces'), None)
            sino = next((h for h in hijos if h.type == 'else'), None)
            e.emitComment(f"-> if  L{t.line}")
            self.genExp(cond)
            savedLoc1 = e.emitSkip(1)
            e.emitComment("if: el salto al else (o al final) va aquí")
            self.cGen(entonces)
            if sino is not None:
                savedLoc2 = e.emitSkip(1)
                e.emitComment("if: el salto al final va aquí")
                currentLoc = e.emitSkip(0)
                e.emitBackup(savedLoc1)
                e.emitRM_Abs('JEQ', ac, currentLoc, "if: saltar al else si es falso")
                e.emitRestore()
                self.cGen(sino)
                currentLoc = e.emitSkip(0)
                e.emitBackup(savedLoc2)
                e.emitRM_Abs('LDA', pc, currentLoc, "salto incondicional al final")
                e.emitRestore()
            else:
                currentLoc = e.emitSkip(0)
                e.emitBackup(savedLoc1)
                e.emitRM_Abs('JEQ', ac, currentLoc, "if: saltar al final si es falso")
                e.emitRestore()
            e.emitComment("<- if")

        elif tipo == 'while':
            cond = next(h for h in hijos if h.type != 'cuerpo')
            cuerpo = next((h for h in hijos if h.type == 'cuerpo'), None)
            e.emitComment(f"-> while  L{t.line}")
            inicio = e.emitSkip(0)
            e.emitComment("while: el salto al final del cuerpo regresa aquí")
            self.genExp(cond)
            savedLoc = e.emitSkip(1)
            self.cGen(cuerpo)
            e.emitRM_Abs('LDA', pc, inicio, "while: regresar a evaluar la condición")
            currentLoc = e.emitSkip(0)
            e.emitBackup(savedLoc)
            e.emitRM_Abs('JEQ', ac, currentLoc, "while: salir si la condición es falsa")
            e.emitRestore()
            e.emitComment("<- while")

        elif tipo in ('do_while', 'do_until'):
            cuerpo = next((h for h in hijos if h.type == 'cuerpo'), None)
            cond = next(h for h in hijos if h.type != 'cuerpo')
            nombre = 'do-while' if tipo == 'do_while' else 'do-until'
            e.emitComment(f"-> {nombre}  L{t.line}")
            inicio = e.emitSkip(0)
            e.emitComment(f"{nombre}: el salto después del cuerpo regresa aquí")
            self.cGen(cuerpo)
            self.genExp(cond)
            if tipo == 'do_while':
                e.emitRM_Abs('JNE', ac, inicio, "do-while: repetir si es verdadera")
            else:
                e.emitRM_Abs('JEQ', ac, inicio, "do-until: repetir si es falsa")
            e.emitComment(f"<- {nombre}")

        else:
            raise ErrorGeneracion(f"Línea {t.line}: sentencia '{tipo}' no soportada")

    # ── Expresiones ─────────────────────────────────────────────────────────
    def genExp(self, t):
        e = self.e
        tipo = t.type

        if tipo == 'numero':
            valor = float(t.value) if t.dtype == 'float' else int(t.value)
            e.emitRM('LDC', ac, valor, 0, f"cargar constante {t.value}")

        elif tipo == 'bool':
            e.emitRM('LDC', ac, 1 if t.value == 'true' else 0, 0, f"cargar {t.value}")

        elif tipo == 'id':
            sim = self._dir(t)
            e.emitRM('LD', ac, sim.direccion, gp, f"cargar valor de {t.value}")

        elif tipo == 'operador_unario':           # !
            self.genExp(_hijos(t)[0])
            e.emitRM('JEQ', ac, 2, pc, "!: saltar si es falso")
            e.emitRM('LDC', ac, 0, 0, "caso verdadero → 0")
            e.emitRM('LDA', pc, 1, pc, "salto incondicional")
            e.emitRM('LDC', ac, 1, 0, "caso falso → 1")

        elif tipo == 'operador':
            op = t.value
            izq, der = _hijos(t)[0], _hijos(t)[1]
            if op in ('&&', '||'):
                self._logico(op, izq, der)
                return
            e.emitComment(f"-> op {op}")
            self.genExp(izq)
            self._push("op: guardar operando izquierdo")
            self.genExp(der)
            self._pop(ac1, "op: recuperar operando izquierdo")
            if op in ARIT:
                e.emitRO(ARIT[op], ac, ac1, ac, f"op {op}")
            elif op == '/':
                if t.dtype == 'float':
                    e.emitRO('DIVF', ac, ac1, ac, "op / (real)")
                else:
                    e.emitRO('DIV', ac, ac1, ac, "op / (entera)")
            elif op == '%':
                e.emitRO('DIV', aux1, ac1, ac, "op %: cociente = a / b")
                e.emitRO('MUL', aux1, aux1, ac, "op %: cociente * b")
                e.emitRO('SUB', ac, ac1, aux1, "op %: a - cociente * b")
            elif op == '^':
                self._potencia(t)
            elif op in SALTO_REL:
                e.emitRO('SUB', ac, ac1, ac, f"op {op}: comparar")
                e.emitRM(SALTO_REL[op], ac, 2, pc, "saltar si es verdadero")
                e.emitRM('LDC', ac, 0, 0, "caso falso")
                e.emitRM('LDA', pc, 1, pc, "salto incondicional")
                e.emitRM('LDC', ac, 1, 0, "caso verdadero")
            else:
                raise ErrorGeneracion(f"Línea {t.line}: operador '{op}' no soportado")
            e.emitComment(f"<- op {op}")

        else:
            raise ErrorGeneracion(f"Línea {t.line}: expresión '{tipo}' no soportada")

    def _logico(self, op, izq, der):
        """&& y || en cortocircuito: si el izquierdo decide, no se evalúa el derecho."""
        e = self.e
        e.emitComment(f"-> op {op}")
        self.genExp(izq)
        saved = e.emitSkip(1)
        self.genExp(der)
        actual = e.emitSkip(0)
        e.emitBackup(saved)
        if op == '&&':
            e.emitRM_Abs('JEQ', ac, actual, "&&: si el izquierdo es falso, resultado 0")
        else:
            e.emitRM_Abs('JNE', ac, actual, "||: si el izquierdo es verdadero, resultado 1")
        e.emitRestore()
        e.emitComment(f"<- op {op}")

    def _potencia(self, t):
        """ac1 = base, ac = exponente (entero). Resultado en ac.
        Si el exponente es negativo se calcula 1 / base^|exp|."""
        e = self.e
        div = 'DIVF' if t.dtype == 'float' else 'DIV'
        e.emitRM('LDC', aux1, 1, 0, "^: resultado = 1")
        e.emitRM('LDA', aux2, 0, ac, "^: contador = exponente")
        e.emitRM('JGE', aux2, 2, pc, "^: ¿exponente negativo?")
        e.emitRM('LDC', aux3, 0, 0, "^: 0")
        e.emitRO('SUB', aux2, aux3, aux2, "^: contador = -exponente")
        inicio = e.emitSkip(0)
        salto = e.emitSkip(1)
        e.emitRO('MUL', aux1, aux1, ac1, "^: resultado = resultado * base")
        e.emitRM('LDA', aux2, -1, aux2, "^: contador - 1")
        e.emitRM_Abs('LDA', pc, inicio, "^: repetir")
        fin = e.emitSkip(0)
        e.emitBackup(salto)
        e.emitRM_Abs('JLE', aux2, fin, "^: terminar cuando contador <= 0")
        e.emitRestore()
        e.emitRM('JGE', ac, 2, pc, "^: si el exponente era negativo...")
        e.emitRM('LDC', aux3, 1, 0, "^: 1")
        e.emitRO(div, aux1, aux3, aux1, "^: resultado = 1 / resultado")
        e.emitRM('LDA', ac, 0, aux1, "^: ac = resultado")


def codeGen(arbol, tabla, codefile=None, nombre=None, trace=True):
    """Genera el código TM del árbol anotado. Si se da `codefile`, lo escribe.
    Devuelve el Emisor (texto() y instrucciones())."""
    gen = GeneradorTM(tabla, trace)
    emisor = gen.generar(arbol, nombre or codefile or 'programa')
    if codefile:
        with open(codefile, 'w', encoding='utf-8') as f:
            f.write(emisor.texto())
    return emisor
