# py2mlog
A python to mindustry logic (mlog) compiler. https://xkcd.com/927/


## Website
Don't want to deal with all the annoying cli stuff? Try py2mlog out in your browser, at https://frantictoaster1024.github.io/py2mlog/.


## Install
```sh
# create and activate a venv
# i guess you could skip this if you wanted to
python -m venv .venv
.venv/Scripts/activate.bat  # or however you activate a venv in your shell
```


There are two options. I'd recommend the first option (from github) because py2mlog is still in its early stages where major bugfixes and changes are not uncommon, and releases can lag behind for weeks.
- Option 1: Latest code from github
    ```sh
    python -m pip install "py2mlog @ git+https://github.com/FranticToaster1024/py2mlog.git"
    ```
    **OR**
    ```sh
    python -m pip install "py2mlog[clipboard] @ git+https://github.com/FranticToaster1024/py2mlog.git"
    ```

- Option 2: Latest release from PyPI
    ```sh
    python -m pip install py2mlog
    ```
    **OR**
    ```sh
    python -m pip install "py2mlog[clipboard]"
    ```

You could probably also use `pipx` or `uv` instead.


## Usage
Basic usage:
```sh
py2mlog path/to/your/file.py
```
The output file will be `path/to/your/file.mlog` by default.

You can also compile all .py files in a folder:
```sh
py2mlog path/to/src/
```

You can compile multiple files/folders at once by passing them as space-separated arguments, like so:
```sh
py2mlog path/to/your/file.py path/to/your/other/file.py path/to/dir/
```

Additionally, you can override output files and folders by listing them as space-separated arguments after `-o` or `--output`. These output paths correspond to the input paths in order, and if there are fewer output paths than input paths, input paths without an output path specified will use the default. For example:
```sh
py2mlog path/to/dir/ path/to/file.py path/to/other/file.py -o path/to/mlog/dir/ file.mlog 
```

In the above example:
- `path/to/dir/` will compile to `path/to/mlog/dir/`,
- `path/to/file.py` will compile to `file.mlog`,
- `path/to/other/file.py` will compile to `path/to/other/file.mlog`.

You can use `-s` or `--stdout` to print the compiled mlog to stdout. This does not override or clash with the other outputs.

You can use `-c` or `--copy` to copy the compiled mlog to clipboard. This does not override or clash with the other outputs. This option requires the clipboard dependency (currently 'pyperclip').

You can use `--no-file` to disable the file output. This must be used with `-s`, `--stdout`, `-c`, or `--copy` otherwise the compiled program has nowhere to go.

You can use `-v` or `--verbose` to set logging level to DEBUG instead of INFO.

You can use `-O <i>`, `--opt-max-iters <i>`, or `--optimizer-maximum-iterations <i>` to set the maximum number of optimizer iterations. Optimizer exits early if no changes were made in the current iteration.
`-O<i>` also works for the shorthand flag and `-O=<i>`/`--opt-max-iters=<i>` works for all aliases.
In the above description, `<i>` represents a positive integer.

Information, warnings, and other diagnostics are printed to stderr.


## Supported features
See [FEATURES.md](doc/FEATURES.md).


## Things to note
- **Do not** use any identifier prefixed with `__p2m`; they are reserved for the compiler.
- Preservation of mindustry floating-point math semantics is not guaranteed.
- Error messages may be inaccurate or misleading.
- The compiler does not check or enforce the 1000 instruction mlog limit or the 500 jump instruction limit.


## WIP/To-do list
- get rid of "lying in intrinsic type hints to generate type stubs"
- disallow accessing constant builtins in store context
- avoid per-alias definitions in generated stub, mainly for functions with docstrings
- world instructions
- **Better errors**
- Config file?
- CLI upgrade?


## AI assistance
Some testcases in [`tests/`](tests/) were generated using AI tools and reviewed/rewritten by me. Parts of configuration files such as [`ci.yml`](.github/workflows/ci.yml), [`publish.yml`](.github/workflows/publish.yml) and [`pyproject.toml`](pyproject.toml) were also AI generated.

Additionally, AI assistance was used in some parts of [`src/`](src/), such as [`func_utils.py`](src/py2mlog/compiler/func_utils.py) and [`script.js`](web/script.js), **but not direct AI generation.** All code in [`src/`](src/) is handwritten.


## Credits
[mimex-data](https://github.com/cardillan/mimex-data) is the main source of data for stuff like mlog builtins, included in this repo as a submodule. I probably messed up here considering it has no license, so hey uh Cardillan if you want me to get rid of this I'm so sorry and please do let me know.

[pyodide](https://github.com/pyodide/pyodide) is used to run the py2mlog python package in a browser.

[pyndustric](https://codeberg.org/Lonami/pyndustric) was the main inspiration for this project. It's really cool, you should check it out! Also much of the user-facing api is similar to pyndustric fOr CoMpAtIbIlItY rEaSoNs!

[minpiler](https://github.com/neumond/minpiler) is really cool too!

Also, thank you to all contributors, users, and members of the mindustry community for your guidance and support!


## Contributing
All contributions are more than welcome!
More information can be found in [CONTRIBUTING.md](CONTRIBUTING.md).
