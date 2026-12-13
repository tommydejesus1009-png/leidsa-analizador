"""Backtest honesto del generador: ¿sus jugadas aciertan más que jugadas al azar?

Para cada sorteo pasado usa SOLO los sorteos anteriores (sin mirar el futuro),
genera jugadas con los mismos filtros de la app y cuenta aciertos contra el
sorteo real. Lo compara con lo que da el azar puro en el Loto (6 de 40).
"""
import math
import random
from math import comb

import pandas as pd

BOLAS = ['Bola_1', 'Bola_2', 'Bola_3', 'Bola_4', 'Bola_5', 'Bola_6']

# Azar puro, 6 de 40
ACIERTOS_MEDIOS_AZAR = 6 * 6 / 40                      # 0.90
PROB_3_O_MAS_AZAR = sum(comb(6, k) * comb(34, 6 - k) for k in (3, 4, 5, 6)) / comb(40, 6)  # ~3.34%


def backtest_generador(df_historial, generar, jugadas_por_sorteo=30,
                       minimo_historia=60, semilla=7, **kwargs_generador):
    """df_historial: como lo da scraper.cargar_datos() (más nuevo primero).
    generar: filtros.generar_predicciones. kwargs: los filtros de la app.
    Devuelve dict con resultados, o {'error': ...}."""
    if df_historial is None or len(df_historial) < minimo_historia + 20:
        return {"error": f"Hacen falta al menos {minimo_historia + 20} sorteos."}

    random.seed(semilla)
    h = df_historial.sort_values('Fecha').reset_index(drop=True)
    medias_por_sorteo, tres_o_mas, total = [], 0, 0

    for t in range(minimo_historia, len(h)):
        pasado = h.iloc[:t].iloc[::-1].reset_index(drop=True)   # igual que la app
        real = {int(h.loc[t, c]) for c in BOLAS}
        df = generar(pasado, jugadas_por_sorteo, jugadas_previas_sets=[], **kwargs_generador)
        if df.empty:
            continue
        aciertos = [len(real & {int(r[c]) for c in BOLAS}) for _, r in df.iterrows()]
        medias_por_sorteo.append(sum(aciertos) / len(aciertos))
        tres_o_mas += sum(1 for a in aciertos if a >= 3)
        total += len(aciertos)

    n = len(medias_por_sorteo)
    media = sum(medias_por_sorteo) / n
    var = sum((m - media) ** 2 for m in medias_por_sorteo) / (n - 1)
    se = math.sqrt(var / n)
    z = (media - ACIERTOS_MEDIOS_AZAR) / se if se > 0 else 0.0
    return {
        "sorteos": n,
        "jugadas": total,
        "aciertos_medios": round(media, 3),
        "aciertos_azar": ACIERTOS_MEDIOS_AZAR,
        "pct_3_o_mas": round(100 * tres_o_mas / total, 2),
        "pct_3_o_mas_azar": round(100 * PROB_3_O_MAS_AZAR, 2),
        "z": round(z, 2),
        "veredicto": ("Le gana al azar de forma significativa" if z > 2
                      else "Igual que el azar"),
    }
