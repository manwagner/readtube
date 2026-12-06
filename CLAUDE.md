# ReadTube

## Claude es el backend LLM

Martin no tiene Ollama corriendo ni API keys seteadas. Para modos `article` / `tldr` / `takeaways`: bajar el transcript y escribirlo yo. **No preguntar por backends.**

Flujo:
1. Correr `readtube "URL" --mode transcript` con el path absoluto del `.venv` (ver abajo) y el `--lang` correcto (ver "Idioma" abajo).
2. Escribir el artículo siguiendo `SKILL.md` (headline propio, magazine style, sin "en este video", sin la publicidad del sponsor). **El artículo va en el mismo idioma del transcript.**
3. Mostrar en el chat. Guardar a archivo solo si lo pide.

Modo `transcript` puro: correr `--mode transcript` y mostrar el output tal cual, sin procesar.

## Idioma (YouTube)

Sin `--lang`, readtube agarra el primer track disponible — frecuentemente subtítulos en inglés (auto-traducidos o manuales) aun cuando el audio del video sea otro idioma. Esto deriva en artículos en idioma equivocado.

**Antes de correr:** chequear el idioma del video (título, canal, descripción) y pasar `--lang` explícito si no es inglés. Para canales hispanohablantes: `--lang es`. Si hay duda, preguntar a Martin antes de bajar.

El binario no está en el PATH global — usar siempre el path absoluto del `.venv` según la máquina:
- **Mac (M2):** `/Users/martinwagner/Projects/ReadTube/.venv/bin/readtube`
- **Book5 (Windows):** `C:/Users/marti/Projects/readtube/.venv/Scripts/python.exe -m readtube`. **No** usar `readtube.exe`: Smart App Control lo bloquea (launcher de pip sin firma).

## Instagram (reels / posts)

URLs de Instagram van por el mismo flujo: readtube baja el audio y lo transcribe local (Parakeet v3 sobre onnxruntime). Instagram no tiene subtítulos.
- **`--lang` no aplica**: el modelo detecta el idioma solo. Ver el idioma en el transcript para escribir el artículo.
- **Login**: si el pedido anónimo falla, reintenta solo con cookies de Firefox (Martin está logueado ahí). `LoginRequiredError` → pedirle que entre a Instagram en Firefox.
- **Cuidar la sesión**: uso personal de a pocos reels es seguro (1 pedido logueado por reel, User-Agent de su Firefox). No armar batches grandes de reels sobre su cuenta principal sin avisarle; para volumen, cuenta secundaria con `--cookies-from-browser firefox:<perfil>`.
- **Texto en pantalla**: sin voz, readtube lee los frames solo (`--frames auto`, default). Con `--frames on` suma el texto en pantalla a la voz: usarlo cuando el reel muestra placas, listas o datos que no se dicen, o para corregir nombres mal oídos. Las líneas vienen con `[on-screen]`; los subtítulos quemados repiten lo hablado, no duplicarlos en el artículo. Tarda ~2 min por reel de 60 s con cortes.
- **"no speech or on-screen text"**: reel de música e imágenes sin texto. Decírselo, no inventar contenido.
- Requiere el extra `[instagram]` (`onnx-asr[hub]`, `av`, `rapidocr`), ya instalado en el venv de Book5. En el Mac: `pip install -e '.[instagram]'` antes del primer uso.
