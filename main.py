import os

from kivy.app import App
from kivy.clock import mainthread
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.checkbox import CheckBox
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

import logica

# --- Android: archivos (SAF), NFC y vibración ---
try:
    from jnius import autoclass, cast, PythonJavaClass, java_method
    from android import activity

    PythonActivity = autoclass("org.kivy.android.PythonActivity")
    Intent = autoclass("android.content.Intent")
    Activity = autoclass("android.app.Activity")
    Context = autoclass("android.content.Context")
    JString = autoclass("java.lang.String")
    InputStreamReader = autoclass("java.io.InputStreamReader")
    BufferedReader = autoclass("java.io.BufferedReader")
    NfcAdapter = autoclass("android.nfc.NfcAdapter")
    MifareClassic = autoclass("android.nfc.tech.MifareClassic")
    ANDROID = True
except Exception:
    ANDROID = False

REQ_KEYS = 1002

BITS_ORDEN = [78, 79, 82, 81, 80]
SECTORES_NECESARIOS = (1, 3)

TEMAS = {
    "oscuro": dict(
        fondo=(0.08, 0.08, 0.10, 1), texto=(0.92, 0.92, 0.92, 1),
        caja=(0.12, 0.12, 0.12, 1), caja_txt=(0.80, 1, 0.80, 1),
        in_bg=(0.20, 0.20, 0.23, 1), in_txt=(0.96, 0.96, 0.96, 1),
        ro_bg=(0.14, 0.14, 0.16, 1), ro_txt=(0.65, 0.75, 0.90, 1),
        panel=(0.15, 0.15, 0.18, 1),
        rojo=(1, 0.45, 0.40, 1), verde=(0.45, 0.90, 0.50, 1)),
    "claro": dict(
        fondo=(0.95, 0.95, 0.96, 1), texto=(0.10, 0.10, 0.10, 1),
        caja=(1, 1, 1, 1), caja_txt=(0.05, 0.25, 0.05, 1),
        in_bg=(1, 1, 1, 1), in_txt=(0, 0, 0, 1),
        ro_bg=(0.88, 0.88, 0.90, 1), ro_txt=(0.20, 0.30, 0.55, 1),
        panel=(0.90, 0.90, 0.93, 1),
        rojo=(0.80, 0.10, 0.05, 1), verde=(0.10, 0.50, 0.15, 1)),
}


if ANDROID:
    class _Lector(PythonJavaClass):
        __javainterfaces__ = ["android/nfc/NfcAdapter$ReaderCallback"]

        def __init__(self, callback):
            super().__init__()
            self._callback = callback

        @java_method("(Landroid/nfc/Tag;)V")
        def onTagDiscovered(self, tag):
            self._callback(tag)


class Interfaz(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(orientation="vertical", padding=dp(12),
                         spacing=dp(6), **kwargs)
        self.contenido = None
        self.tema = "oscuro"
        self.claves = []
        self.modo = None
        self.bloques_escribir = []
        self.tarjeta_vista = False
        self.tarjeta_uid = ""
        self.nfc_ok = self._nfc_disponible()

        self.labels = []
        self.inputs = []
        self.readonly = []
        self.checks = []

        # Cabecera
        cabecera = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(6))
        cabecera.add_widget(self._lbl("[b]Editor MIFARE[/b]", dp(40), "19sp",
                                      markup=True))
        self.boton_tema = Button(text="Modo claro", size_hint_x=None,
                                 width=dp(118), font_size="14sp")
        self.boton_tema.bind(on_release=self._cambiar_tema)
        cabecera.add_widget(self.boton_tema)
        self.add_widget(cabecera)

        # Estado NFC (con UID)
        self.aviso = self._lbl("", dp(26), "15sp")
        self.add_widget(self.aviso)

        # Claves
        fila_keys = BoxLayout(size_hint_y=None, height=dp(50), spacing=dp(6))
        fila_keys.add_widget(self._boton("Cargar .keys", self.cargar_keys, dp(50)))
        self.keys_label = self._lbl("", dp(50), "13sp")
        fila_keys.add_widget(self.keys_label)
        self.add_widget(fila_keys)

        # --- Sector 1 ---
        self.add_widget(self._lbl("Sector 1 · 5º byte (0-255):", dp(24), "15sp"))
        self.sector1_ok = False
        fila = BoxLayout(size_hint_y=None, height=dp(70), spacing=dp(6))
        izq = BoxLayout(orientation="vertical")
        izq.add_widget(self._lbl("En la tarjeta", dp(20), "12sp"))
        self.valor_orig = self._caja_ro()
        izq.add_widget(self.valor_orig)
        fila.add_widget(izq)
        fila.add_widget(self._lbl("->", dp(70), "22sp", ancho=dp(24)))
        der = BoxLayout(orientation="vertical")
        der.add_widget(self._lbl("Nuevo", dp(20), "12sp"))
        self.valor_byte4 = self._campo("0-255")
        der.add_widget(self.valor_byte4)
        fila.add_widget(der)
        self.add_widget(fila)

        # --- Sector 3: bits 78-82 como tabla (bit / actual / antes), sin líneas ---
        self.add_widget(self._lbl("Sector 3 · bits 78-82:", dp(24), "15sp"))
        self.sector3_ok = False
        self.bits_cb = {}       # fila "actual" (editable)
        self.bits_antes = {}    # fila "antes" (solo lectura)
        panel = self._panel(dp(136))
        tabla = GridLayout(cols=6, size_hint_y=None, height=dp(100), spacing=dp(1))
        tabla.add_widget(self._lbl("bit", dp(30), "13sp"))
        for numero in BITS_ORDEN:
            tabla.add_widget(self._lbl(str(numero), dp(30), "15sp"))
        tabla.add_widget(self._lbl("actual", dp(34), "13sp"))
        for numero in BITS_ORDEN:
            cb = CheckBox(disabled=True)
            cb.bind(active=lambda *_: self._resumen_bits())
            self.bits_cb[numero] = cb
            self.checks.append(cb)
            tabla.add_widget(cb)
        tabla.add_widget(self._lbl("antes", dp(34), "13sp"))
        for numero in BITS_ORDEN:
            cb = CheckBox(disabled=True)
            self.bits_antes[numero] = cb
            self.checks.append(cb)
            tabla.add_widget(cb)
        panel.add_widget(tabla)
        self.resumen_bits = self._lbl("Acerca una tarjeta para leer.", dp(24), "14sp")
        panel.add_widget(self.resumen_bits)
        self.add_widget(panel)

        # Escribir (aparece al detectar tarjeta)
        self.fila_bot = BoxLayout(size_hint_y=None, height=dp(56), spacing=dp(6))
        self.boton_escribir = self._boton("Escribir y verificar", self.escribir, dp(56))
        self.add_widget(self.fila_bot)

        # Log
        self.log_scroll = ScrollView(size_hint_y=1)
        self.log = Label(text="", font_name="RobotoMono-Regular", font_size="13sp",
                         size_hint_y=None, halign="left", valign="top")
        self.log.bind(width=lambda *_: setattr(self.log, "text_size",
                                               (self.log.width, None)))
        self.log.bind(texture_size=lambda *_: setattr(self.log, "height",
                                                      self.log.texture_size[1]))
        self.log_scroll.add_widget(self.log)
        self.add_widget(self.log_scroll)

        self._cargar_claves_guardadas()
        self._set_estado_keys()
        self._aplicar_tema()
        self._set_aviso("incompat" if not self.nfc_ok else "buscando")

        self._lector = _Lector(self._tag_detectada) if ANDROID and self.nfc_ok else None
        self.activar_lector()

        if os.environ.get("FORZAR_DETECTADA") == "1":
            self._marcar_detectada_sync("A1B2C3D4")

    # --- fábricas ---
    def _lbl(self, texto, alto, fuente, markup=False, ancho=None):
        l = Label(text=texto, size_hint_y=None, height=alto, font_size=fuente,
                  markup=markup)
        if ancho is not None:
            l.size_hint_x = None
            l.width = ancho
        self.labels.append(l)
        return l

    def _panel(self, alto):
        from kivy.graphics import Color, RoundedRectangle
        p = BoxLayout(orientation="vertical", size_hint_y=None, height=alto,
                      padding=dp(6), spacing=dp(2))
        with p.canvas.before:
            self._panel_col = Color(*TEMAS[self.tema]["panel"])
            self._panel_rect = RoundedRectangle(radius=[dp(22)])
        p.bind(pos=lambda *_: setattr(self._panel_rect, "pos", p.pos),
               size=lambda *_: setattr(self._panel_rect, "size", p.size))
        return p

    def _boton(self, texto, cb, alto):
        b = Button(text=texto, size_hint_y=None, height=alto, font_size="15sp")
        b.bind(on_release=cb)
        return b

    def _campo(self, pista):
        t = TextInput(multiline=False, size_hint_y=None, height=dp(46),
                      input_filter="int", input_type="number",
                      hint_text=pista, font_size="18sp")
        self.inputs.append(t)
        return t

    def _caja_ro(self):
        t = TextInput(multiline=False, readonly=True, size_hint_y=None,
                      height=dp(46), hint_text="--", font_size="18sp")
        self.readonly.append(t)
        return t

    # --- tema / aviso ---
    def _cambiar_tema(self, *_):
        self.tema = "claro" if self.tema == "oscuro" else "oscuro"
        self._aplicar_tema()

    def _aplicar_tema(self):
        t = TEMAS[self.tema]
        Window.clearcolor = t["fondo"]
        self.boton_tema.text = "Modo claro" if self.tema == "oscuro" else "Modo oscuro"
        for l in self.labels:
            l.color = t["texto"]
        for inp in self.inputs:
            inp.background_color = t["in_bg"]
            inp.foreground_color = t["in_txt"]
            inp.hint_text_color = (0.5, 0.5, 0.5, 1)
        for ro in self.readonly:
            ro.background_color = t["ro_bg"]
            ro.foreground_color = t["ro_txt"]
        for cb in self.checks:
            cb.color = t["texto"]
        self.log.color = t["caja_txt"]
        if hasattr(self, "_panel_col"):
            self._panel_col.rgba = t["panel"]
        self._color_aviso()

    def _set_aviso(self, estado):
        self.aviso_estado = estado
        if estado == "incompat":
            self.aviso.text = "Este móvil no es compatible con MIFARE Classic"
        elif estado == "detectada":
            self.aviso.text = f"Tarjeta detectada · UID: {self.tarjeta_uid}"
        else:
            self.aviso.text = "Acerca una tarjeta MIFARE Classic"
        self._color_aviso()

    def _color_aviso(self):
        t = TEMAS[self.tema]
        estado = getattr(self, "aviso_estado", "buscando")
        if estado == "incompat":
            self.aviso.color = t["rojo"]
        elif estado == "detectada":
            self.aviso.color = t["verde"]
        else:
            self.aviso.color = t["texto"]

    def _set_estado_keys(self):
        if self.claves:
            self.keys_label.text = f"{len(self.claves)} claves\n(recordadas)"
        else:
            self.keys_label.text = "sin claves\n(por defecto)"

    # --- log ---
    def _set_log(self, texto):
        self.log.text = texto
        self.log_scroll.scroll_y = 1

    # --- sector 3 ---
    def valor_bits_actual(self):
        valor = 0
        for numero, cb in self.bits_cb.items():
            if cb.active:
                valor |= (1 << (numero - 78))
        return valor

    def _resumen_bits(self):
        if not self.sector3_ok:
            return
        v = self.valor_bits_actual()
        self.resumen_bits.text = f"Valor = {v}   ({format(v, '05b')} binario)"

    def _cargar_estado(self):
        dump = logica.DumpMCT(self.contenido)
        b1 = dump.get_bloque(1, 1)
        if b1 is not None and b1.strip("-") != "":
            valor = logica._bloque_a_bytes(b1)[logica.IDX_VALOR]
            self.valor_orig.text = str(valor)
            self.valor_byte4.text = str(valor)
            self.sector1_ok = True
        else:
            self.valor_orig.text = "sin leer"
            self.valor_byte4.text = ""
            self.sector1_ok = False
        b3 = dump.get_bloque(3, 0)
        if b3 is not None and b3.strip("-") != "":
            valor = logica.valor_bits_de_bloque(logica._bloque_a_bytes(b3))
            for numero, cb in self.bits_cb.items():
                cb.disabled = False
                cb.active = bool(valor & (1 << (numero - 78)))
            for numero, cb in self.bits_antes.items():
                cb.active = bool(valor & (1 << (numero - 78)))
            self.sector3_ok = True
            self._resumen_bits()
        else:
            self.sector3_ok = False
            for cb in list(self.bits_cb.values()) + list(self.bits_antes.values()):
                cb.active = False
                cb.disabled = True
            self.resumen_bits.text = "Sector 3 sin leer: no se puede editar."

    # --- claves ---
    def _ruta_claves(self):
        try:
            base = App.get_running_app().user_data_dir
        except Exception:
            base = os.path.expanduser("~")
        return os.path.join(base, "claves.keys")

    def _cargar_claves_guardadas(self):
        try:
            p = self._ruta_claves()
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    self.claves = logica.parse_keys(f.read())
        except Exception:
            pass

    def cargar_keys(self, *_):
        if ANDROID:
            self._saf_abrir(self._keys_cargadas)
        else:
            ruta = os.environ.get("MCT_KEYS", "")
            try:
                with open(ruta, encoding="utf-8") as f:
                    self._keys_cargadas(f.read())
            except OSError as e:
                self._set_log(f"No se pudo abrir: {e}")

    @mainthread
    def _keys_cargadas(self, contenido):
        self.claves = logica.parse_keys(contenido)
        try:
            with open(self._ruta_claves(), "w", encoding="utf-8") as f:
                f.write(contenido)
        except Exception:
            pass
        self._set_estado_keys()
        if self.nfc_ok:
            self._set_log("Claves guardadas. Acerca la tarjeta para descifrar los sectores.")

    def _claves_a_probar(self):
        return self.claves if self.claves else logica.CLAVES_DEFECTO

    # --- SAF abrir (solo para .keys) ---
    def _saf_abrir(self, callback):
        self._saf_cb = callback
        intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
        intent.addCategory(Intent.CATEGORY_OPENABLE)
        intent.setType("*/*")
        act = cast("android.app.Activity", PythonActivity.mActivity)
        act.startActivityForResult(intent, REQ_KEYS)

    def _on_activity_result(self, request, result, intent):
        if request != REQ_KEYS or result != Activity.RESULT_OK or intent is None:
            return
        uri = intent.getData()
        resolver = cast("android.app.Activity", PythonActivity.mActivity).getContentResolver()
        flujo = resolver.openInputStream(uri)
        lector = BufferedReader(InputStreamReader(flujo, "UTF-8"))
        lineas = []
        linea = lector.readLine()
        while linea is not None:
            lineas.append(linea)
            linea = lector.readLine()
        lector.close()
        self._saf_cb("\n".join(lineas))

    # --- procesar / escribir ---
    def _procesar(self):
        if self.contenido is None:
            self._set_log("Primero acerca una tarjeta.")
            return None
        valor_bits = self.valor_bits_actual() if self.sector3_ok else None
        try:
            return logica.procesar_dump(self.contenido,
                                        valor_byte4=self.valor_byte4.text,
                                        valor_bits=valor_bits)
        except ValueError as e:
            self._set_log(f"Error: {e}")
            return None

    def escribir(self, *_):
        res = self._procesar()
        if res is None:
            return
        nuevo, log = res
        dump = logica.DumpMCT(nuevo)
        objetivo = []
        for s, i in ((1, 1), (1, 2), (3, 0)):
            b = dump.get_bloque(s, i)
            if b and logica.es_hex32(b):
                objetivo.append((s, i, b))
        if not objetivo:
            self._set_log("No hay bloques válidos que escribir.")
            return
        self.bloques_escribir = objetivo
        self.modo = "escribir"
        nums = ", ".join(str(logica.bloque_absoluto(s, i)) for s, i, _ in objetivo)
        self._set_log(f"{log}\n\nAcerca la tarjeta para escribir y verificar los bloques {nums}.")

    # --- NFC ---
    def _nfc_disponible(self):
        forzar = os.environ.get("FORZAR_NFC")
        if forzar in ("0", "1"):
            return forzar == "1"
        if not ANDROID:
            return False
        try:
            act = cast("android.app.Activity", PythonActivity.mActivity)
            adaptador = NfcAdapter.getDefaultAdapter(act)
            pm = act.getPackageManager()
            return adaptador is not None and pm.hasSystemFeature("com.nxp.mifare")
        except Exception:
            return False

    def activar_lector(self):
        if not (ANDROID and self.nfc_ok and self._lector):
            return
        try:
            act = cast("android.app.Activity", PythonActivity.mActivity)
            activity.bind(on_activity_result=self._on_activity_result)
            adaptador = NfcAdapter.getDefaultAdapter(act)
            flags = (NfcAdapter.FLAG_READER_NFC_A |
                     NfcAdapter.FLAG_READER_SKIP_NDEF_CHECK)
            adaptador.enableReaderMode(act, self._lector, flags, None)
        except Exception:
            pass

    def desactivar_lector(self):
        if not (ANDROID and self.nfc_ok):
            return
        try:
            act = cast("android.app.Activity", PythonActivity.mActivity)
            NfcAdapter.getDefaultAdapter(act).disableReaderMode(act)
        except Exception:
            pass

    def _vibrar(self, ms):
        if not ANDROID:
            return
        try:
            act = cast("android.app.Activity", PythonActivity.mActivity)
            vib = act.getSystemService(Context.VIBRATOR_SERVICE)
            try:
                VibrationEffect = autoclass("android.os.VibrationEffect")
                eff = VibrationEffect.createOneShot(ms, VibrationEffect.DEFAULT_AMPLITUDE)
                vib.vibrate(eff)
            except Exception:
                vib.vibrate(ms)
        except Exception:
            pass

    def _reconectar(self, mc):
        try:
            mc.close()
        except Exception:
            pass
        try:
            mc.connect()
        except Exception:
            pass

    def _auth(self, mc, sector):
        for clave in self._claves_a_probar():
            k = bytes(clave)
            try:
                if mc.authenticateSectorWithKeyA(sector, k):
                    return True
            except Exception as e:
                self._ultimo_err = str(e)
            self._reconectar(mc)
            try:
                if mc.authenticateSectorWithKeyB(sector, k):
                    return True
            except Exception as e:
                self._ultimo_err = str(e)
            self._reconectar(mc)
        return False

    def _tag_detectada(self, tag):
        try:
            uid = tag.getId()
            self.tarjeta_uid = bytes((x & 0xFF) for x in uid).hex().upper()
        except Exception:
            self.tarjeta_uid = "?"
        self._marcar_detectada(self.tarjeta_uid)
        self._vibrar(120)
        try:
            mc = MifareClassic.get(tag)
            if mc is None:
                self._log("La tarjeta no es MIFARE Classic.")
                return
            mc.connect()
            try:
                if self.modo == "escribir":
                    self._escribir_tag(mc)
                else:
                    self._leer_tag(mc)
            finally:
                mc.close()
        except Exception as e:
            self._log(f"Error con la tarjeta: {e}")
        finally:
            self.modo = None

    def _leer_tag(self, mc):
        self._ultimo_err = None
        bloques = {}
        sectores_ok = 0
        bloqueados = []
        for sector in SECTORES_NECESARIOS:
            if self._auth(mc, sector):
                sectores_ok += 1
                base = mc.sectorToBlock(sector)
                for indice in range(logica.BLOQUES_POR_SECTOR):
                    try:
                        datos = mc.readBlock(base + indice)
                        bloques[(sector, indice)] = bytes((x & 0xFF) for x in datos).hex().upper()
                    except Exception as e:
                        self._ultimo_err = str(e)
                        bloques[(sector, indice)] = None
            else:
                bloqueados.append(sector)
        self._dump_desde_tag(logica.construir_mct(bloques), sectores_ok, bloqueados)

    def _escribir_tag(self, mc):
        ok, fallos, errores, verif = 0, [], [], []
        for sector, indice, hexs in self.bloques_escribir:
            if logica.es_trailer(indice):
                continue
            abs_b = logica.bloque_absoluto(sector, indice)
            datos = bytes.fromhex(hexs)
            escrito = False
            ultimo = "ninguna clave autentica el sector"
            for clave in self._claves_a_probar():
                k = bytes(clave)
                for nombre, usar_b in (("A", False), ("B", True)):
                    try:
                        if usar_b:
                            autenticado = mc.authenticateSectorWithKeyB(sector, k)
                        else:
                            autenticado = mc.authenticateSectorWithKeyA(sector, k)
                    except Exception as e:
                        ultimo = f"auth {nombre}: {e}"
                        autenticado = False
                    if not autenticado:
                        self._reconectar(mc)
                        continue
                    try:
                        mc.writeBlock(abs_b, datos)
                    except Exception as e:
                        ultimo = f"clave {nombre}: {e}"
                        self._reconectar(mc)
                        continue
                    # Verificar: releer el bloque y comparar
                    try:
                        leido = bytes((x & 0xFF) for x in mc.readBlock(abs_b))
                        if leido == datos:
                            verif.append(abs_b)
                        else:
                            errores.append(f"bloque {abs_b}: verificación distinta")
                    except Exception as e:
                        errores.append(f"bloque {abs_b}: no verificado ({e})")
                    escrito = True
                    break
                if escrito:
                    break
            if escrito:
                ok += 1
            else:
                fallos.append(abs_b)
                errores.append(f"bloque {abs_b}: {ultimo}")
        self._fin_escritura(ok, fallos, errores, verif)

    @mainthread
    def _marcar_detectada(self, uid):
        self._marcar_detectada_sync(uid)

    def _marcar_detectada_sync(self, uid):
        self.tarjeta_uid = uid
        self.tarjeta_vista = True
        self._set_aviso("detectada")
        if self.boton_escribir.parent is None:
            self.fila_bot.add_widget(self.boton_escribir)

    @mainthread
    def _dump_desde_tag(self, texto, sectores_ok, bloqueados):
        self.contenido = texto
        total = len(SECTORES_NECESARIOS)
        msg = f"Tarjeta leída. {sectores_ok} de {total} sectores (1 y 3) descifrados."
        if bloqueados:
            msg += ("\nSin clave (----): sectores " +
                    ", ".join(map(str, bloqueados)) +
                    ".\nCarga un .keys con esas claves y vuelve a acercar la tarjeta.")
        if sectores_ok == 0:
            if getattr(self, "_ultimo_err", None):
                msg += f"\n(Detalle: {self._ultimo_err})"
            elif not self.claves:
                msg += "\n(Sin .keys: se probaron claves por defecto, solo válidas en tarjetas vírgenes.)"
        self._set_log(msg)
        self._cargar_estado()

    @mainthread
    def _fin_escritura(self, ok, fallos, errores, verif):
        msg = f"Escritos {ok} bloques."
        if verif:
            msg += f"\nVerificados OK: {', '.join(map(str, verif))}."
        if fallos:
            msg += f"\nFallaron: {', '.join(map(str, fallos))}."
        if errores:
            msg += "\n" + "\n".join(errores)
        self._set_log(self.log.text + "\n\n" + msg)
        self._cargar_estado()
        self._vibrar(300 if (ok and not fallos and not errores) else 120)

    @mainthread
    def _log(self, texto):
        self._set_log(texto)


class EditorMctApp(App):
    title = "Editor MIFARE"

    def build(self):
        self.interfaz = Interfaz()
        return self.interfaz

    def on_resume(self):
        self.interfaz.activar_lector()
        return True

    def on_pause(self):
        self.interfaz.desactivar_lector()
        return True


if __name__ == "__main__":
    EditorMctApp().run()
