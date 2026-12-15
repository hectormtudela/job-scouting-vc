# Job Scout (versión clase)

Un buscador de ofertas de empleo que funciona **en tu ordenador**. Lee tu CV, rellena tu perfil solo y busca en LinkedIn, portales de empleo y empresas. No necesita cuentas, ni claves, ni IA: tu CV no sale de tu equipo.

## Sobre este proyecto

Este proyecto es una **versión ampliada** de [job-scout](https://github.com/JuanFranCrater/job-scout), una herramienta que creó **Juan Francisco Benítez López**. La idea y la base son suyas, y le doy todo el mérito:

- GitHub: [github.com/JuanFranCrater](https://github.com/JuanFranCrater)
- LinkedIn: [linkedin.com/in/juanfbenlop](https://www.linkedin.com/in/juanfbenlop/)

Las ampliaciones las he hecho yo, junto a Claude (la IA de Anthropic): el panel con interfaz, la lectura automática del CV, la nota según los años de experiencia y los idiomas, el detector de ofertas "remotas con trampa", los salarios normalizados, las tendencias y alguna cosa más. Lo he hecho a base de *vibe coding*, es decir, programando con la IA y probando sobre la marcha.

Lo empecé **por pura curiosidad, para ver si funcionaba**, y lo comparto para **ayudar a mis compañeros de clase a buscar empresas y trabajo**.

Al estar hecho así, puede tener fallos. Revisa siempre lo que te propone (perfil, notas y ofertas) antes de fiarte. Es una ayuda, no una verdad absoluta.

## Cómo usarlo (Windows)

1. Instala [Python 3.10 o superior](https://www.python.org/downloads/) marcando la casilla **Add python.exe to PATH**.
2. Descarga este repositorio (**Code → Download ZIP**) y descomprímelo.
3. Haz doble clic en **`iniciar.bat`**. La primera vez tarda unos minutos.
4. Se abre el navegador: **sube tu CV**, elige tu país y tu ciudad y pulsa **Guardar y buscar de nuevo**.

Una búsqueda tarda varios minutos. No la lances muchas veces seguidas: LinkedIn limita las consultas repetidas.

**Mac / Linux:** en una terminal, dentro de la carpeta `app`:
`python3 -m venv .venv && .venv/bin/pip install -r ../requirements.txt && .venv/bin/python -m playwright install chromium && .venv/bin/python app.py`

## Privacidad

Tu CV, tu perfil y las ofertas se guardan solo en la carpeta `app` de tu ordenador y están excluidos de Git: si subes cambios a GitHub, no se envían.

## Licencia

MIT, igual que el proyecto original (ver `LICENSE`).

---

*Proyecto original: Juan Francisco Benítez López. Ampliaciones (interfaz, lectura del CV, notas, detectores y tendencias): **Héctor Miguel Tudela**, desarrolladas con Claude.*
