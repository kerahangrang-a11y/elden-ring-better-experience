# NPC Spawner 1.2.2-beta

> **Beta.** Funciona, pero todavía se está terminando: puede tener detalles por pulir. Si algo falla, ayuda un informe con `NpcSpawner.log`.

Invoca a cualquier enemigo, jefe o NPC de Elden Ring donde estés, para probar builds, ajustes y mods.

Funciona en **Elden Ring 1.17, 1.17.1 y 1.17.2, versión mundial y japonesa, PC** (eldenring.exe 2.7.0.0, 2.7.1.0, 2.7.1.1, 2.7.2.0 y 2.7.2.1). Probado en el juego en la 1.17.2 mundial; en las demás se han encontrado en sus ejecutables todas las partes del juego que usa, pero no se han probado en el juego.
**Solo sin conexión**, con Easy Anti-Cheat desactivado. Usa el creador de personajes de depuración del propio juego.

## Qué hace

- **Invocar a cualquiera:** todas las filas de NpcParam del juego y del DLC, por nombre (en el idioma del juego o en inglés) o por ID.
- **Listas ordenadas:** por tipo (jefes, enemigos, invasores y NPC hostiles, cenizas y aliados, otros NPC) y por la zona de los mapas del juego donde aparece cada uno (114 zonas en 9 áreas).
- **Dónde está y cuánto aguanta:** cada fila de las listas muestra la primera zona donde el juego coloca a ese personaje («+2»: dos más) y la vida con la que aparece, con el escalado por zona del juego (Margit: 4174). En la lista de invocados, la página de cada personaje muestra todas sus zonas y su vida: la base, el escalado por zona y el ataque.
- **Un nombre por fila:** las filas muestran el nombre del juego, en su idioma, con la fase o la forma como un sufijo corto («(phase 2)») y la zona acortada cuando la fila no cabe en el menú F11. El nombre inglés de la comunidad, si es otro, sale en la página del personaje invocado («Also called») y la búsqueda lo sigue encontrando.
- **Cada personaje como jefe, enemigo, aliado o NPC:** cada personaje sale una vez por cada forma de invocarlo: **[boss]** si es jefe, y luego **[enemy]** (o **[invader]**), **[ally]** y **[NPC]**. Si el juego tiene una fila propia para esa forma, se usa en su bando (Millicent: su invasora, su versión de señal de invocación y su NPC); si no, se usa la mejor fila del personaje en ese bando. Al elegir una, «Side» se pone a juego. Sin filas sin nombre, muñecos, cadáveres ni los sustitutos invisibles del juego para lo que se usa o con lo que se habla (hogueras, altares...). «Every row» muestra todas las filas del juego, con las variantes de cada zona.
- **Su propia IA:** cada personaje aparece con la IA que le dan los mapas del juego.
- **Cuántos, dónde y cómo:** hasta 20 de una vez, delante de ti, encima, sobre tu objetivo fijado, en un punto guardado o al azar; en línea, en círculo o en cuadrícula.
- **Bando:** el del juego, de tu lado, enemigo tuyo y de tus aliados, o NPC neutral: cualquier personaje puede ser cualquiera de ellos. Al cambiarlo cambian también los ya invocados.
- **Los aliados te siguen y pelean como las cenizas (activado por defecto):** un NPC de señal de invocación (Millicent, Nepheli...) aparece como su invocación, con su propia IA, y el juego lo trata como compañero: camina detrás de ti y pelea a tu lado. Un humano sin versión de combate puesto de tu lado pelea con la IA de una ceniza humana. Desactivado, una fila aliada aparece como su versión invasora de tu lado: pelea, pero no te sigue.
- **Los aliados no se quedan atrás (opcional, desactivado por defecto):** «Allies left behind catch up» (`FollowDistance`, en metros): un aliado a más de 6 m recibe su punto de vuelta detrás de ti, así que un jefe o un enemigo de tu lado, cuya IA no sigue por sí sola, camina detrás de ti (despacio); uno que se queda más lejos que esa distancia se acerca, mientras está a tu espalda y fuera de la vista.
- **IA:** activa, en pausa o quieta (se anima, pero ni se mueve ni ataca).
- **Vida:** vida al aparecer, vida infinita, invulnerable.
- **Daño, escalado de NG+ y tamaño:** el daño que reciben (del 0 % al 400 % del del juego), uno de los efectos de escalado de NG+ del juego (multiplica vida y ataque; el menú muestra cuánto) y su tamaño (solo la apariencia: sus golpes siguen siendo los del juego).
- **Jefes como jefes:** los jefes se reconocen por la marca de jefe del propio juego, y un jefe cuyas fases son personajes distintos sale con cada fase bajo el nombre de su barra de vida: Malenia, Blade of Miquella y Malenia, Goddess of Rot (su segunda fase, completa con sus alas). Experimental: «Boss health bar» muestra la barra de jefe del juego para un jefe invocado (solo [boss]). Los eventos de su arena (cambios de fase, recompensas) no se ejecutan; el mod hace los pocos sin los que un jefe no puede luchar: Starscourge Radahn vuelve a bajar de su salto de meteoro, y el Tibia Mariner espera entre teletransportes como en su mapa. Promised Consort Radahn se queda en su primera fase: la segunda empieza con el evento de su arena.
- **Humanos con su equipo:** los NPC humanos y los invasores aparecen con su cuerpo, su cara y su equipo, como les dan los mapas del juego. «Looks» elige otro de los aspectos que el juego da a un personaje (Millicent con o sin su prótesis...).
- **Equipo:** en la lista de invocados, quítale piezas a un humano (armas, armadura, cara y pelo, talismanes, hechizos); vuelve a aparecer en el sitio sin ellas.
- **Partes del modelo:** en la lista de invocados, muestra u oculta cada parte del modelo de un personaje (las alas de Malenia, la ropa de su primera fase, su espada...); vuelve a aparecer en el sitio con ellas.
- **Los cuerpos se quedan (opcional, desactivado por defecto):** «Spawned bodies stay»: solo para los personajes que invoca, el cuerpo de uno muerto se queda donde cayó, quieto, con las partes que tenía en vida y sin repetir su desvanecimiento una y otra vez (para Keep bodies de NativeTweaks). Desactivado, mueren como en el juego y se desvanecen.
- **Grupos y peleas:** pon personajes en el grupo A o B y haz que peleen: A contra B (los dos contra ti), A de tu lado contra B, o todos contra todos.
- **Personajes invocados:** una lista con la vida, el bando y la IA de cada uno; trae a uno hasta ti, cúralo, cambia su IA, su bando o su grupo, o quítalo.
- **Favoritos y presets:** guarda los personajes que más usas y, con un nombre, qué y cómo invocar (NpcSpawner-favorites.ini, NpcSpawner-presets.ini).
- **Reiniciar a todos** (curarlos y devolverlos a su sitio; los muertos vuelven a aparecer), **quitar el último**, **quitar a todos**.
- **Límite de personajes activos:** el juego mantiene unos 60 personajes activos y desactiva enemigos del mapa por cada invocado. Subir el límite los mantiene (experimental, cuesta rendimiento).

## Dos menús

- **F11:** un menú de diálogo, como el de un mercader, con todas las acciones y ajustes y las listas por tipo y por zona. No necesita ningún otro mod. Con NativeTweaks r157 o posterior (necesita el ERNativeUI que viene con él), este menú es la fila **NPC Spawner** del menú de diálogo común de NativeTweaks (F11 por defecto) y la tecla F11 propia de NPC Spawner no hace nada.
- **NativeTweaks:** con [NativeTweaks](https://www.nexusmods.com/eldenring/mods/11339) r155 o posterior, el menú completo está en el menú Sistema, pestaña NativeTweaks, entrada NPC Spawner, con el buscador por nombre y sus filtros. Usa el ERNativeUI que trae NativeTweaks; con el ERNativeUI oficial los resultados de la búsqueda no se actualizan.

## Atajos

Los eliges tú: cualquier tecla con Ctrl, Shift o Alt, o ninguna, para cada acción. Se asignan en el menú de diálogo (Hotkeys...: elige una acción y pulsa las teclas nuevas), en la pestaña de NativeTweaks (Hotkeys) o en `[Hotkeys]` de `NpcSpawner.ini`. Los cambios se aplican al momento, sin reiniciar. Solo funcionan con la ventana del juego delante. Los de serie:

| Teclas | Acción |
|---|---|
| F11 | Menú de diálogo (con NativeTweaks r157+: su menú F11, fila NPC Spawner) |
| Ctrl+F6 | Invocar con los ajustes actuales |
| Ctrl+Shift+F6 | Invocar otra vez el último |
| Ctrl+F5 | Guardar tu posición como punto de aparición |
| Ctrl+F7 | IA de todos: activa, en pausa, quieta |
| Ctrl+F8 | Bando de todos: el suyo o el tuyo |
| Ctrl+F9 | Reiniciar a todos |
| Ctrl+F10 | Quitar el último |
| Ctrl+Shift+F10 | Quitar a todos |

## Instalación

El archivo trae una carpeta `DLLs` con `NpcSpawner.dll` y `NpcSpawner.ini`. Mantenlos juntos.

- **Mod Organizer 2:** instala el archivo como un mod y actívalo. Tu MO2 necesita un soporte de Elden Ring que cargue los mods de DLL desde la carpeta DLLs de cada mod.
- **Mod Engine 3:** añade `DLLs/NpcSpawner.dll` a `[[natives]]` en tu perfil.
- **Mod Engine 2:** copia la carpeta DLLs dentro de `mod` y añade `mod\DLLs\NpcSpawner.dll` a `external_dlls` en `config_eldenring.toml`.

Con NativeTweaks, carga esta DLL **después de ERNativeUI.dll y antes de NativeTweaks.dll**: si carga demasiado tarde, falta la entrada del menú (el log dice «register_provider failed (8)») y el menú de F11 sigue funcionando.

## Ajustes y log

Todas las opciones están en `NpcSpawner.ini`, y cada línea está explicada. Se vuelve a leer en cada invocación. «Save these settings» en el menú lo escribe.
En cuanto un menú cambia un ajuste, se usan los ajustes del menú en vez de los del INI hasta cerrar el juego (los atajos siguen al INI cuando cambia).
El límite de personajes activos y los presupuestos de actualización (`MaxActive`, `UpdateNear`, `UpdateFar`) siguen subidos hasta cerrar el juego, aunque se quiten todos los invocados.
El log es `NpcSpawner.log`, junto a la DLL (con MO2, en `overwrite\DLLs`). Empieza de cero en cada arranque.

## Idiomas

El menú está en inglés, y en chino simplificado cuando el juego está en chino simplificado (`NpcSpawner.schinese.txt` junto a la DLL). Los nombres de personajes y zonas salen siempre del juego, en su idioma. Para traducir el menú, copia `NpcSpawner.lang-template.txt` como `NpcSpawner.<idioma>.txt` (el idioma de Steam del juego: `tchinese`, `japanese`, `koreana`, `french`, `german`, `spanish`, `latam`, `italian`, `polish`, `brazilian`, `russian`, `thai`, `arabic`) o como `NpcSpawner.lang.txt` (se usa sea cual sea el idioma del juego), y rellena cada línea `tr:`. Lo que quede vacío sigue en inglés. El archivo se lee al construir el menú, al arrancar el juego.

## Conviene saber

- Los invocados no se guardan: desaparecen en la siguiente pantalla de carga.
- Los personajes que solo salen en cinemáticas o que forman parte de un jefe mayor pueden quedarse quietos o verse mal, y algunos jefes dependen de los eventos de su arena.
- Hasta 76 invocados a la vez (la lista de depuración del juego), 30 por defecto.
- Los jefes y enemigos de tu lado solo te siguen con «Allies left behind catch up», y despacio: su IA no sigue por sí sola.
- Muchos humanos o jefes grandes a la vez bajan el rendimiento (como lo harían en el juego).
- Fallo conocido: el cuerpo de Malenia pierde sus partes unos segundos después de morir (su animación de muerte las oculta; vuelven cuando el cuerpo se queda quieto).
- Algunos personajes solo existen en una postura: el modelo de Ranni es el de ella sentada en su silla.

## Créditos

- Nombres de las filas de NpcParam y de las zonas de los mapas: [Smithbox](https://github.com/vawser/Smithbox) de Vawser (MIT).
- Bindings de Elden Ring fromsoftware-rs de Vincent Swarte y colaboradores, pelite y windows-rs de Microsoft.

Consulta `THIRD-PARTY-NOTICES.txt`.
