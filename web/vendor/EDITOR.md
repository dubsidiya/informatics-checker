The editor uses local files only. JetBrains Mono regular (Latin and Cyrillic)
is from @fontsource/jetbrains-mono 5.3.1, with its OFL license in jetbrains-mono/.
The Python parser is bundled from the following MIT-licensed npm packages.
Licenses are in lezer-python/. To reproduce it in an empty temporary directory:

```sh
npm install --ignore-scripts @lezer/python@1.1.22 @lezer/lr@1.4.14 @lezer/common@1.5.7 @lezer/highlight@1.2.5 esbuild@0.28.2
./node_modules/.bin/esbuild node_modules/@lezer/python/dist/index.js --bundle --format=iife --global-name=PythonGrammar --minify --outfile=parser.min.js --footer:js='if(typeof module!=="undefined")module.exports=PythonGrammar;'
```

Copy parser.min.js to web/vendor/lezer-python/. No build step is required to run the site.
