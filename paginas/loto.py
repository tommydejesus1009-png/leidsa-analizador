import streamlit as st
import pandas as pd
import datetime
from datetime import timedelta
import pytz
import modulos.scraper as scraper
import modulos.fisica_filtros as filtros
import modulos.gsheets_helper as gsh
import modulos.wheeling as wheeling
import modulos.analisis_avanzado as av
import modulos.backtest as bt

COLS_BOVEDA = ['Fecha Generada', 'Socio', 'Bola_1', 'Bola_2', 'Bola_3',
               'Bola_4', 'Bola_5', 'Bola_6', 'Loto_Mas', 'Super_Mas', 'Suma']
BOLAS_COLS = ['Bola_1', 'Bola_2', 'Bola_3', 'Bola_4', 'Bola_5', 'Bola_6']
DIAS_ES = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']

if 'memoria_loto' not in st.session_state:
    st.session_state.memoria_loto = pd.DataFrame(columns=COLS_BOVEDA)

tz_rd = pytz.timezone('America/Santo_Domingo')
ahora = datetime.datetime.now(tz_rd)
hoy_str = ahora.strftime("%Y-%m-%d %H:%M")  # con hora: decide a qué sorteo va la jugada


def normalizar_fecha_iso(texto):
    try:
        f = pd.to_datetime(str(texto), errors='coerce')
        return None if pd.isna(f) else f.strftime('%Y-%m-%d')
    except Exception:
        return None


def sorteo_de_la_jugada(fecha_generada, fechas_sorteos):
    """Devuelve la fecha (YYYY-MM-DD) del ÚNICO sorteo al que va una jugada:
    el primero que se celebra (8:55 PM) después de generarla.
    Jugadas viejas guardadas sin hora cuentan desde las 00:00 de ese día."""
    f = pd.to_datetime(str(fecha_generada), errors='coerce')
    if pd.isna(f):
        return None
    for fs in sorted(fechas_sorteos):
        if pd.Timestamp(fs) + pd.Timedelta(hours=20, minutes=55) > f:
            return fs
    return None  # su sorteo todavía no ha salido


def proximo_sorteo(ahora):
    for delta in range(0, 8):
        cand = (ahora + timedelta(days=delta)).replace(hour=20, minute=55, second=0, microsecond=0)
        if cand.weekday() in (2, 5) and cand > ahora:
            return cand
    return None


def ultimo_sorteo_esperado(ahora):
    for delta in range(0, 8):
        cand = (ahora - timedelta(days=delta)).replace(hour=20, minute=55, second=0, microsecond=0)
        if cand.weekday() in (2, 5) and cand <= ahora:
            return cand
    return None


# --- AUTO-SYNC (una vez por sesión) ---
if 'auto_sync_loto' not in st.session_state:
    st.session_state.auto_sync_loto = True
    with st.spinner("🔄 Sincronizando sorteos Leidsa..."):
        try:
            scraper.actualizar_csv()
        except Exception:
            pass

# --- CONEXIÓN ---
ws, err_conn = gsh.conectar_worksheet(None)
modo_celular = ws is None
df_gsheets = gsh.leer_df(ws, COLS_BOVEDA) if not modo_celular else pd.DataFrame(columns=COLS_BOVEDA)

df_boveda = pd.concat([df_gsheets, st.session_state.memoria_loto], ignore_index=True)
df_boveda = df_boveda.dropna(subset=['Bola_1']).drop_duplicates().reset_index(drop=True)

st.title("🎯 Loto Leidsa")
if modo_celular:
    st.caption("📱 Modo Celular — guardado local")
    with st.expander("⚠️ Error de conexión Google Sheets"):
        st.code(err_conn or "Sin detalles")
else:
    st.caption("☁️ Conectado a Google Sheets")

df_historial = scraper.cargar_datos()
if not df_historial.empty:
    df_historial['Fecha'] = df_historial['Fecha'].apply(normalizar_fecha_iso)
    df_historial = df_historial.dropna(subset=['Fecha'])

# --- BANNER DE SORTEO ---
prox = proximo_sorteo(ahora)
if prox:
    faltan = prox - ahora
    h, m = divmod(int(faltan.total_seconds()) // 60, 60)
    st.info(f"⏳ Próximo sorteo: **{DIAS_ES[prox.weekday()]} {prox.strftime('%d-%m')}** a las 8:55 PM — faltan **{h}h {m}m**")

ult = ultimo_sorteo_esperado(ahora)
if ult is not None and not df_historial.empty:
    fecha_max = df_historial['Fecha'].max()
    if fecha_max < ult.strftime('%Y-%m-%d'):
        st.warning(f"📡 El sorteo del **{ult.strftime('%d-%m')}** aún no aparece en la base. Dale a Sincronizar en unos minutos.")

# --- SIDEBAR ---
with st.sidebar:
    st.header("⚙️ Configuración Loto")
    if st.button("🔄 Sincronizar Leidsa", width='stretch'):
        with st.spinner("Actualizando..."):
            exito, mensaje = scraper.actualizar_csv()
            if exito:
                st.success(mensaje)
                st.rerun()
            else:
                st.error(mensaje)

    st.divider()
    st.subheader("📊 Stats en vivo")
    if not df_historial.empty:
        stats = filtros.estadisticas_suma(df_historial)
        st.metric("Suma media", f"{stats['media']}")
        st.metric("Rango típico (±1σ)",
                  f"{int(stats['media']-stats['std'])} - {int(stats['media']+stats['std'])}")
        st.caption(f"Base: {len(df_historial)} sorteos")

    st.divider()
    st.subheader("🛡️ Filtros de Generación")
    suma_default = (80, 150)
    if not df_historial.empty:
        stats = filtros.estadisticas_suma(df_historial)
        suma_default = (max(60, int(stats['media'] - stats['std'])),
                        min(200, int(stats['media'] + stats['std'])))
    rango_suma = st.slider("Rango de Suma", 60, 200, suma_default)
    usar_gauss = st.checkbox("Campana de Gauss (favorece suma central)", value=True)
    spread_decenas = st.checkbox("Distribuir por decenas", value=True)
    descartar_pares = st.checkbox("Filtro Paridad (descarta 6-0)", value=True)
    descartar_terminaciones = st.checkbox("Filtro Terminaciones", value=True)
    descartar_consecutivos = st.checkbox("Filtro Consecutivos", value=True)
    filtro_historico = st.checkbox("Anti-Clones (no repetir ganadores)", value=True)

    st.divider()
    if st.button("🧹 Limpiar memoria temporal", width='stretch'):
        st.session_state.memoria_loto = pd.DataFrame(columns=COLS_BOVEDA)
        st.rerun()

# --- ORÁCULO ---
st.subheader("👁️ El Oráculo: Radar de Aciertos")
aciertos_detectados = []
if not df_historial.empty and not df_boveda.empty:
    sorteos_por_fecha = {r['Fecha']: {int(r[c]) for c in BOLAS_COLS}
                         for _, r in df_historial.iterrows()}
    for _, mi_j in df_boveda.iterrows():
        try:
            mis_nums = {int(mi_j[c]) for c in BOLAS_COLS}
            f_sorteo = sorteo_de_la_jugada(mi_j['Fecha Generada'], sorteos_por_fecha.keys())
            if not f_sorteo:
                continue
            hits = mis_nums & sorteos_por_fecha[f_sorteo]
            if len(hits) >= 3:
                aciertos_detectados.append({
                    "Fecha Sorteo": f_sorteo,
                    "Socio": mi_j.get('Socio', 'Tommy'),
                    "Aciertos": len(hits),
                    "Números": sorted(hits)
                })
        except Exception:
            continue

if aciertos_detectados:
    aciertos_detectados.sort(key=lambda x: x['Aciertos'], reverse=True)
    for a in aciertos_detectados[:10]:
        emoji = "🔥🔥🔥" if a['Aciertos'] >= 5 else "🔥🔥" if a['Aciertos'] == 4 else "🔥"
        st.success(f"{emoji} **{a['Fecha Sorteo']}** — **{a['Socio']}** pegó {a['Aciertos']}: {a['Números']}")
    if len(aciertos_detectados) > 10:
        st.caption(f"... y {len(aciertos_detectados) - 10} más")
else:
    st.info("Radar vigilando... sin aciertos de 3+ números aún.")
st.caption("Cada jugada se compara solo con el sorteo para el que se generó. "
           "Al azar, una jugada pega 3 o más el 3,3% de las veces.")

st.divider()
tab1, tab2, tab3, tab4, tab5 = st.tabs(
    ["🔮 Individual", "🤝 Sindicato", "🎡 Rueda", "📂 Historial", "📊 Análisis"])


def guardar_jugadas(df_append, etiqueta="jugadas"):
    st.session_state.memoria_loto = pd.concat(
        [st.session_state.memoria_loto, df_append], ignore_index=True)
    if not modo_celular and ws is not None:
        df_final = pd.concat([df_gsheets, st.session_state.memoria_loto],
                             ignore_index=True).drop_duplicates().reset_index(drop=True)
        ok, err = gsh.escribir_df(ws, df_final, COLS_BOVEDA)
        if ok:
            st.success(f"✅ {len(df_append)} {etiqueta} guardadas en Google Sheets.")
        else:
            st.warning(f"⚠️ Guardado local. Error nube: {err}")
    else:
        st.warning("⚠️ Modo Celular: en memoria. Toma screenshot.")


def mostrar_con_score(df):
    def color_score(v):
        if v >= 75:
            return 'background-color: #1B5E20; color: white'
        if v >= 50:
            return 'background-color: #F9A825; color: black'
        return 'background-color: #B71C1C; color: white'
    st.dataframe(df.style.map(color_score, subset=['Score']),
                 hide_index=True, width='stretch')
    st.caption("🎯 Score: mide el estilo de la jugada (suma, decenas, calientes/atrasados). "
               "No cambia la probabilidad de ganar: en el backtest las jugadas 🟢 aciertan igual que las 🔴.")


with tab1:
    st.subheader("Modo Francotirador")
    c1, c2 = st.columns([2, 1])
    with c1:
        nombre_jug = st.text_input("Nombre del jugador", "Tommy")
    with c2:
        cant_jug = st.number_input("Cantidad", 1, 20, 5)

    if st.button("🚀 Generar Jugadas", width='stretch', type="primary"):
        with st.spinner("Procesando matrices..."):
            df_nuevas = filtros.generar_predicciones(
                df_historial, cant_jug, rango_suma, descartar_pares,
                descartar_terminaciones, descartar_consecutivos, filtro_historico, [],
                usar_gauss=usar_gauss, spread_decenas=spread_decenas)
        if df_nuevas.empty:
            st.error("⚠️ No se pudieron generar jugadas. Afloja los filtros.")
        else:
            filas = [[hoy_str, nombre_jug] + [int(r[c]) for c in BOLAS_COLS] +
                     [int(r['Loto_Mas']), int(r['Super_Mas']), int(r['Suma'])]
                     for _, r in df_nuevas.iterrows()]
            guardar_jugadas(pd.DataFrame(filas, columns=COLS_BOVEDA))
            mostrar_con_score(df_nuevas)

with tab2:
    st.subheader("Sindicato de Socios")
    nombres_in = st.text_input("Nombres separados por coma", "Tommy, Amigo")
    cant_in = st.number_input("Jugadas por socio", 1, 10, 2)
    lista_socios = [n.strip() for n in nombres_in.split(",") if n.strip()]

    if st.button("🔥 Forjar Bloque", width='stretch', type="primary"):
        total = len(lista_socios) * cant_in
        with st.spinner(f"Generando {total} jugadas..."):
            df_nuevas = filtros.generar_predicciones(
                df_historial, total, rango_suma, descartar_pares,
                descartar_terminaciones, descartar_consecutivos, filtro_historico, [],
                usar_gauss=usar_gauss, spread_decenas=spread_decenas)
        if len(df_nuevas) < total:
            st.error(f"⚠️ Solo salieron {len(df_nuevas)} de {total}. Afloja filtros.")
        else:
            filas = []
            for i, socio in enumerate(lista_socios):
                sub = df_nuevas.iloc[i*cant_in:(i+1)*cant_in]
                st.markdown(f"#### 👤 **{socio}**")
                mostrar_con_score(sub)
                for _, r in sub.iterrows():
                    filas.append([hoy_str, socio] + [int(r[c]) for c in BOLAS_COLS] +
                                 [int(r['Loto_Mas']), int(r['Super_Mas']), int(r['Suma'])])
            guardar_jugadas(pd.DataFrame(filas, columns=COLS_BOVEDA), "jugadas del sindicato")

with tab3:
    st.subheader("🎡 Sistema de Rueda (Wheeling)")
    st.markdown("""
    Reparte tu grupo de números favoritos en varios boletos de forma que,
    **si** cierta cantidad de ellos sale, se **garantiza** al menos un premio.
    """)
    st.caption("⚠️ No aumenta la probabilidad de que salgan tus números (sigue siendo azar). "
               "Optimiza cómo cubres la inversión del grupo.")

    nums_txt = st.text_input("Tus números favoritos (separados por espacio o coma)",
                             "3 7 10 14 20 24 29 35 38 40")
    try:
        nums_grupo = [int(x) for x in nums_txt.replace(",", " ").split() if x.strip()]
        nums_grupo = sorted(set(n for n in nums_grupo if 1 <= n <= 40))
    except Exception:
        nums_grupo = []

    cA, cB = st.columns(2)
    with cA:
        objetivo = st.selectbox("SI salen esta cantidad de mis números...",
                                [4, 5, 6], index=0)
    with cB:
        garantia = st.selectbox("...garantízame al menos", [3, 4, 5], index=0)

    max_bol = st.slider("Máximo de boletos", 5, 100, 40)

    if st.button("🎡 Generar Rueda", width='stretch', type="primary"):
        if len(nums_grupo) < 6:
            st.error("Necesitas al menos 6 números.")
        elif garantia > objetivo:
            st.error("La garantía no puede ser mayor que los aciertos objetivo.")
        else:
            with st.spinner("Calculando cobertura óptima..."):
                boletos, info = wheeling.generar_rueda(
                    nums_grupo, garantia=garantia,
                    aciertos_objetivo=objetivo, max_boletos=max_bol)

            st.session_state.rueda_loto = (boletos, info, objetivo, garantia)

    if st.session_state.get('rueda_loto'):
        boletos, info, objetivo, garantia = st.session_state.rueda_loto
        if info.get("error"):
            st.error(info["error"])
        else:
            m1, m2, m3 = st.columns(3)
            m1.metric("Boletos", info["n_boletos"])
            m2.metric("Costo total", f"RD$ {info['costo']:,}")
            m3.metric("Cobertura", f"{info['cobertura_pct']}%")

            if info["completa"]:
                st.success(f"✅ Garantía COMPLETA: si salen {objetivo} de tus "
                           f"{info['n_numeros']} números, tendrás mínimo {garantia} aciertos asegurados.")
            else:
                st.warning(f"Cobertura parcial ({info['cobertura_pct']}%). "
                           f"Sube el máximo de boletos para garantía completa.")

            df_bol = pd.DataFrame(boletos, columns=[f"N{i}" for i in range(1, 7)])
            df_bol.index = [f"Boleto {i+1}" for i in range(len(boletos))]
            st.dataframe(df_bol, width='stretch')

            # Guardar a bóveda opcional
            if st.button("💾 Guardar rueda en bóveda"):
                import random as _r
                filas = []
                for b in boletos:
                    filas.append([hoy_str, "Rueda"] + list(b) +
                                 [_r.randint(1, 12), _r.randint(1, 15), sum(b)])
                guardar_jugadas(pd.DataFrame(filas, columns=COLS_BOVEDA), "boletos de rueda")

with tab4:
    st.subheader("📂 Bóveda de Jugadas")
    if df_boveda.empty:
        st.info("Bóveda vacía.")
    else:
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Total jugadas", len(df_boveda))
        c2.metric("Socios", df_boveda['Socio'].nunique())
        c3.metric("Aciertos", len(aciertos_detectados))
        c4.metric("Mejor pegada", f"{max([a['Aciertos'] for a in aciertos_detectados], default=0)} nums")

        st.divider()
        f1, f2 = st.columns(2)
        with f1:
            filtro_socio = st.selectbox("Filtrar por socio",
                ['Todos'] + sorted(df_boveda['Socio'].dropna().unique().tolist()))
        with f2:
            filtro_fecha = st.selectbox("Filtrar por fecha",
                ['Todas'] + sorted(df_boveda['Fecha Generada'].dropna().astype(str).unique().tolist(), reverse=True))

        df_filtrado = df_boveda.copy()
        if filtro_socio != 'Todos':
            df_filtrado = df_filtrado[df_filtrado['Socio'] == filtro_socio]
        if filtro_fecha != 'Todas':
            df_filtrado = df_filtrado[df_filtrado['Fecha Generada'].astype(str) == filtro_fecha]

        st.caption(f"Mostrando {len(df_filtrado)} jugadas")

        def resaltar(row):
            if df_historial.empty:
                return [''] * len(row)
            f_sorteo = sorteo_de_la_jugada(row['Fecha Generada'], df_historial['Fecha'].tolist())
            if not f_sorteo:
                return [''] * len(row)
            s = df_historial[df_historial['Fecha'] == f_sorteo].iloc[0]
            gan = {int(s[c]) for c in BOLAS_COLS}
            estilos = [''] * len(row)
            max_ac = 0
            for i, col in enumerate(row.index):
                if col in BOLAS_COLS and pd.notnull(row[col]) and int(row[col]) in gan:
                    estilos[i] = 'background-color: #FFD700; color: black; font-weight: bold'
                    max_ac += 1
            if max_ac >= 6:
                return ['background-color: #FF4B4B; color: white; font-weight: bold'] * len(row)
            return estilos

        df_show = df_filtrado.sort_values(by="Fecha Generada", ascending=False)
        st.dataframe(df_show.style.apply(resaltar, axis=1), width='stretch', height=400)
        st.caption("🟡 Acierto | 🔴 MATRIZ GANADORA")

        st.divider()
        st.subheader("📈 Stats por socio")
        stats_socio = df_boveda.groupby('Socio').size().reset_index(name='Jugadas')
        ac_socio = {}
        for a in aciertos_detectados:
            ac_socio[a['Socio']] = ac_socio.get(a['Socio'], 0) + 1
        stats_socio['Aciertos'] = stats_socio['Socio'].map(lambda s: ac_socio.get(s, 0))
        st.dataframe(stats_socio.sort_values('Jugadas', ascending=False),
                     hide_index=True, width='stretch')

with tab5:
    a1, a2 = st.columns(2)
    with a1:
        st.subheader("🔥 Top 10 Calientes (30 sorteos)")
        if not df_historial.empty:
            df_frec = filtros.analizar_frecuencias(df_historial, ventana_dias=30)
            st.dataframe(df_frec.sort_values('Apariciones', ascending=False).head(10),
                         hide_index=True, width='stretch')
    with a2:
        st.subheader("❄️ Top 10 Atrasados")
        if not df_historial.empty:
            st.dataframe(filtros.analizar_atrasados(df_historial).head(10),
                         hide_index=True, width='stretch')

    st.divider()
    st.subheader("📊 Mapa de Frecuencias Histórico")
    if not df_historial.empty:
        df_ft = filtros.analizar_frecuencias(df_historial)
        df_ft['Bola'] = df_ft['Bola'].astype(str)
        st.bar_chart(df_ft.set_index('Bola'))

    st.divider()
    st.subheader("🔗 Pares que más salen juntos")
    if not df_historial.empty:
        df_pares = av.pares_frecuentes(df_historial, top=15)
        st.dataframe(df_pares, hide_index=True, width='stretch')
        st.caption("Parejas de números que más veces han coincidido en un mismo sorteo (por azar, pero curioso).")

    st.divider()
    st.subheader("🧪 Test de Imparcialidad (Chi-cuadrado)")
    if not df_historial.empty:
        res = av.test_chi_cuadrado(df_historial)
        if res.get("error"):
            st.info(res["error"])
        else:
            cc1, cc2 = st.columns(2)
            with cc1:
                st.metric("Veredicto", res["veredicto"])
                st.metric("Estadístico χ²", f"{res['chi2']}")
            with cc2:
                st.metric("Umbral 'justo' (95%)", f"< {res['critico_95']}")
                st.caption(f"Basado en {res['sorteos']} sorteos. "
                           f"Cada número debería salir ~{res['esperado']} veces.")
            st.info(res["detalle"])
            st.caption(f"📈 Más frecuente: número {res['mas_sale'][0]} ({res['mas_sale'][1]} veces) · "
                       f"📉 Menos frecuente: número {res['menos_sale'][0]} ({res['menos_sale'][1]} veces)")

    st.divider()
    st.subheader("🔬 ¿El generador le gana al azar? (backtest)")
    st.caption("Para cada sorteo pasado genera jugadas usando solo los sorteos anteriores, "
               "con tus filtros actuales, y cuenta aciertos contra el resultado real.")
    if st.button("Correr backtest", key="bt_loto") and not df_historial.empty:
        with st.spinner("Probando sorteo por sorteo..."):
            res_bt = bt.backtest_generador(
                df_historial, filtros.generar_predicciones, jugadas_por_sorteo=20,
                rango_suma=rango_suma, descartar_pares=descartar_pares,
                descartar_terminaciones=descartar_terminaciones,
                descartar_consecutivos=descartar_consecutivos,
                filtro_historico=filtro_historico, usar_gauss=usar_gauss,
                spread_decenas=spread_decenas)
        if res_bt.get("error"):
            st.info(res_bt["error"])
        else:
            b1, b2, b3 = st.columns(3)
            b1.metric("Aciertos por jugada", res_bt["aciertos_medios"],
                      f"azar: {res_bt['aciertos_azar']}", delta_color="off")
            b2.metric("Jugadas con 3+", f"{res_bt['pct_3_o_mas']}%",
                      f"azar: {res_bt['pct_3_o_mas_azar']}%", delta_color="off")
            b3.metric("Veredicto", res_bt["veredicto"], f"z = {res_bt['z']}", delta_color="off")
            st.caption(f"{res_bt['sorteos']} sorteos, {res_bt['jugadas']} jugadas. "
                       "z mayor que 2 sería una ventaja real; entre -2 y 2 es azar.")

    st.divider()
    st.subheader("📜 Últimos 30 sorteos oficiales")
    if not df_historial.empty:
        st.dataframe(df_historial.head(30), hide_index=True, width='stretch')