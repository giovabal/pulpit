# Third-party libraries and fonts

The browser libraries and the fonts the pages use, so that no page asks another host for anything.
Each is the work of its authors, under the licence beside it. The files are the ones the libraries
publish, minified; sigma, graphology and @sigma/node-border are built together into the modules of
`sigma/`, three.js into one module.

| Folder | Library and version | Licence | Used for |
|:--|:--|:--|:--|
| `bootstrap/` | bootstrap 5.3.9, @popperjs/core 2.11.8 | MIT | layout and components of every page |
| `bootstrap-icons/` | bootstrap-icons 1.13.2 | MIT | the icon font |
| `chartjs/` | chart.js 4.6.3, chartjs-plugin-zoom 3.0.2, chartjs-plugin-annotation 3.1.0 | MIT | the charts |
| `lottie-web/` | lottie-web 5.13.0 | MIT | animated custom emoji (web app only, not copied into an export) |
| `three/` | three 0.188.0 | MIT | the 3D map |
| `sigma/` | sigma 4.1.3, graphology 0.26.0, @sigma/node-border 4.0.1, events 3.3.0, graphology-utils 2.5.2 | MIT | the 2D map |
| `fonts/` | IBM Plex Mono, IBM Plex Sans, IBM Plex Serif (Google Fonts v20, v23; subsets: cyrillic, cyrillic-ext, greek, latin, latin-ext, symbols2, vietnamese) | SIL OFL 1.1 | the typefaces |

Written by Pulpit's `vendor.py`, which names each version and rebuilds every file: do not edit by hand.
