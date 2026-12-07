"""Simulador de la máquina TM (Tiny Machine), portado de tm.c (Louden).

Carga un archivo .tm (las líneas «loc: OP args»; las que empiezan con «*»
son comentarios) y ejecuta las instrucciones con 8 registros, memoria de
instrucciones (iMem) y memoria de datos (dMem). Al iniciar, dMem[0] guarda la
dirección máxima, como en tm.c.

Instrucciones RO (registro-registro):   OP r,s,t
    HALT  IN  OUT  ADD  SUB  MUL  DIV
    INF  OUTC  DIVF                    ← extensiones del proyecto
Instrucciones RM / RA (registro-memoria):   OP r,d(s)    m = d + reg[s]
    LD  ST  LDA  LDC  JLT  JLE  JGT  JGE  JEQ  JNE

Extensiones (el lenguaje del proyecto tiene float y cadenas):
    · Los registros y la memoria guardan enteros o reales.
    · LDC acepta una constante real:  LDC 0,2.5(0)
    · DIV  división entera truncada hacia cero (como en C, igual que tm.c)
    · DIVF división real
    · IN   lee un entero;  INF lee un real
    · OUT  imprime el valor de reg[r] (sin salto de línea)
    · OUTC imprime el carácter chr(reg[r]); el generador manda 10 al final de cada cout

Para la interfaz gráfica, IN/INF no bloquean: `paso()` devuelve
ESPERA_ENTRADA y la ejecución sigue cuando se llama `dar_entrada(texto)`.
"""

import math
import re

IADDR_SIZE = 8192
DADDR_SIZE = 1024
NO_REGS = 8
PC_REG = 7

OPS_RO = {'HALT', 'IN', 'OUT', 'ADD', 'SUB', 'MUL', 'DIV', 'INF', 'OUTC', 'DIVF'}
OPS_RM = {'LD', 'ST'}
OPS_RA = {'LDA', 'LDC', 'JLT', 'JLE', 'JGT', 'JGE', 'JEQ', 'JNE'}

# Resultados de un paso (stepResultTab de tm.c)
OK = 'OK'
HALT = 'HALT'
ESPERA_ENTRADA = 'ESPERA_ENTRADA'
ERR_IMEM = 'ERR_IMEM'
ERR_DMEM = 'ERR_DMEM'
ERR_DIV_CERO = 'ERR_DIV_CERO'

MENSAJES = {
    OK: 'OK',
    HALT: 'Programa terminado (HALT)',
    ERR_IMEM: 'Error: dirección de instrucción fuera de rango',
    ERR_DMEM: 'Error: dirección de datos fuera de rango',
    ERR_DIV_CERO: 'Error: división entre cero',
}

_RE_LINEA = re.compile(r'^\s*(\d+)\s*:\s*([A-Za-z]+)\s+(.*)$')
_NUM = r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?'
_RE_RO = re.compile(rf'^\s*({_NUM})\s*,\s*({_NUM})\s*,\s*({_NUM})')
_RE_RM = re.compile(rf'^\s*({_NUM})\s*,\s*({_NUM})\s*\(\s*({_NUM})\s*\)')


class ErrorCarga(Exception):
    pass


def _numero(texto):
    if re.fullmatch(r'[-+]?\d+', texto):
        return int(texto)
    return float(texto)


def formatear(v):
    """Texto de un valor impreso por OUT."""
    if isinstance(v, float):
        v = round(v, 6)
        if v.is_integer() and abs(v) < 1e15:
            return f"{v:.1f}"
        return f"{v:.6f}".rstrip('0').rstrip('.')
    return str(v)


class Instruccion:
    __slots__ = ('op', 'a1', 'a2', 'a3', 'linea')

    def __init__(self, op, a1=0, a2=0, a3=0, linea=None):
        self.op, self.a1, self.a2, self.a3, self.linea = op, a1, a2, a3, linea

    def __str__(self):
        if self.op in OPS_RO:
            return f"{self.op:>5s} {self.a1},{self.a2},{self.a3}"
        return f"{self.op:>5s} {self.a1},{formatear(self.a2)}({self.a3})"


def cargar(texto):
    """Lee el texto de un .tm (readInstructions de tm.c). Devuelve iMem."""
    iMem = [Instruccion('HALT') for _ in range(IADDR_SIZE)]
    for nlinea, linea in enumerate(texto.splitlines(), 1):
        s = linea.strip()
        if not s or s.startswith('*'):
            continue
        m = _RE_LINEA.match(s)
        if not m:
            raise ErrorCarga(f"Línea {nlinea}: se esperaba «dirección: instrucción»")
        loc, op, resto = int(m.group(1)), m.group(2).upper(), m.group(3)
        if loc >= IADDR_SIZE:
            raise ErrorCarga(f"Línea {nlinea}: dirección {loc} fuera de la memoria")
        if op in OPS_RO:
            a = _RE_RO.match(resto)
            if not a:
                raise ErrorCarga(f"Línea {nlinea}: operandos de {op} no válidos")
            r, s_, t = (int(_numero(x)) for x in a.groups())
            iMem[loc] = Instruccion(op, r, s_, t, nlinea)
        elif op in OPS_RM or op in OPS_RA:
            a = _RE_RM.match(resto)
            if not a:
                raise ErrorCarga(f"Línea {nlinea}: operandos de {op} no válidos")
            r, d, s_ = a.groups()
            iMem[loc] = Instruccion(op, int(_numero(r)), _numero(d),
                                    int(_numero(s_)), nlinea)
        else:
            raise ErrorCarga(f"Línea {nlinea}: código de operación desconocido «{op}»")
        for reg in (iMem[loc].a1,) + ((iMem[loc].a3,) if op not in OPS_RO
                                      else (iMem[loc].a2, iMem[loc].a3)):
            if not 0 <= reg < NO_REGS:
                raise ErrorCarga(f"Línea {nlinea}: registro {reg} no válido")
    return iMem


class MaquinaTM:
    def __init__(self, texto_tm, salida=None):
        """salida: función que recibe el texto que imprime OUT / OUTC."""
        self.iMem = cargar(texto_tm)
        self.salida = salida or (lambda s: print(s, end=''))
        self.reiniciar()

    def reiniciar(self):
        self.reg = [0] * NO_REGS
        self.dMem = [0] * DADDR_SIZE
        self.dMem[0] = DADDR_SIZE - 1
        self.pasos = 0
        self.entrada = None          # texto pendiente para IN / INF
        self.estado = OK

    # ── Entrada ─────────────────────────────────────────────────────────────
    def tipo_entrada(self):
        """'entero' o 'real' según la instrucción que espera entrada."""
        return 'real' if self.iMem[self.reg[PC_REG]].op == 'INF' else 'entero'

    def dar_entrada(self, texto):
        """Valida el texto para el IN/INF pendiente. Devuelve un mensaje de
        error o None si se aceptó."""
        texto = texto.strip()
        if self.tipo_entrada() == 'entero':
            if not re.fullmatch(r'[-+]?\d+', texto):
                return f"Valor no válido «{texto}»: se esperaba un número entero"
        else:
            try:
                float(texto)
            except ValueError:
                return f"Valor no válido «{texto}»: se esperaba un número"
        self.entrada = texto
        return None

    # ── Ejecución (stepTM de tm.c) ──────────────────────────────────────────
    def paso(self):
        reg, dMem = self.reg, self.dMem
        pc = reg[PC_REG]
        if not isinstance(pc, int) or not 0 <= pc < IADDR_SIZE:
            return ERR_IMEM
        reg[PC_REG] = pc + 1
        ins = self.iMem[pc]
        op, r = ins.op, ins.a1

        if op in OPS_RO:
            s, t = ins.a2, ins.a3
            if op == 'HALT':
                reg[PC_REG] = pc
                return HALT
            if op in ('IN', 'INF'):
                if self.entrada is None:
                    reg[PC_REG] = pc          # repetir esta instrucción
                    return ESPERA_ENTRADA
                texto, self.entrada = self.entrada, None
                reg[r] = int(texto) if op == 'IN' else float(texto)
            elif op == 'OUT':
                self.salida(formatear(reg[r]))
            elif op == 'OUTC':
                self.salida(chr(int(reg[r])))
            elif op == 'ADD':
                reg[r] = reg[s] + reg[t]
            elif op == 'SUB':
                reg[r] = reg[s] - reg[t]
            elif op == 'MUL':
                reg[r] = reg[s] * reg[t]
            elif op == 'DIV':
                if reg[t] == 0:
                    return ERR_DIV_CERO
                a, b = reg[s], reg[t]
                if isinstance(a, int) and isinstance(b, int):
                    q = abs(a) // abs(b)
                    reg[r] = q if (a < 0) == (b < 0) else -q
                else:
                    reg[r] = math.trunc(a / b)
            elif op == 'DIVF':
                if reg[t] == 0:
                    return ERR_DIV_CERO
                reg[r] = reg[s] / reg[t]
        else:
            m = ins.a2 + reg[ins.a3]
            if op in ('LD', 'ST'):
                if not isinstance(m, int) or not 0 <= m < DADDR_SIZE:
                    return ERR_DMEM
                if op == 'LD':
                    reg[r] = dMem[m]
                else:
                    dMem[m] = reg[r]
            elif op == 'LDA':
                reg[r] = m
            elif op == 'LDC':
                reg[r] = ins.a2
            elif op == 'JLT':
                if reg[r] < 0: reg[PC_REG] = m
            elif op == 'JLE':
                if reg[r] <= 0: reg[PC_REG] = m
            elif op == 'JGT':
                if reg[r] > 0: reg[PC_REG] = m
            elif op == 'JGE':
                if reg[r] >= 0: reg[PC_REG] = m
            elif op == 'JEQ':
                if reg[r] == 0: reg[PC_REG] = m
            elif op == 'JNE':
                if reg[r] != 0: reg[PC_REG] = m
        self.pasos += 1
        return OK

    def ejecutar(self, max_pasos=None):
        """Ejecuta hasta HALT, error, espera de entrada o `max_pasos` pasos.
        Devuelve el estado (OK significa que se agotaron los pasos)."""
        n = 0
        while max_pasos is None or n < max_pasos:
            estado = self.paso()
            if estado != OK:
                self.estado = estado
                return estado
            n += 1
        self.estado = OK
        return OK


def main():
    """Uso en terminal:  python -m tm_simulator.tm archivo.tm"""
    import sys
    sys.stdout.reconfigure(encoding='utf-8')
    if len(sys.argv) != 2:
        print("uso: python -m tm_simulator.tm <archivo.tm>")
        return 1
    with open(sys.argv[1], encoding='utf-8') as f:
        try:
            tm = MaquinaTM(f.read(), salida=lambda s: print(s, end='', flush=True))
        except ErrorCarga as ex:
            print(f"Error al cargar: {ex}")
            return 1
    print(f"Simulador TM: {sys.argv[1]}")
    while True:
        estado = tm.ejecutar()
        if estado == ESPERA_ENTRADA:
            while True:
                try:
                    texto = input(f"Ingrese un valor {tm.tipo_entrada()} (IN): ")
                except EOFError:
                    print("\nEntrada terminada.")
                    return 1
                error = tm.dar_entrada(texto)
                if error is None:
                    break
                print(error)
            continue
        print(f"\n{MENSAJES[estado]}. Instrucciones ejecutadas: {tm.pasos}")
        return 0 if estado == HALT else 1


if __name__ == '__main__':
    raise SystemExit(main())
