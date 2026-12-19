# Node.js and npm essentials

## Runtime checks
node --check file.js validates syntax without running. node file.js runs it.
package.json: {"name", "version", "scripts": {"start": "node server.js"}, "dependencies": {}}.

## HTTP servers (no framework)
const http = require('http'); http.createServer((req,res)=>{res.end('ok')}).listen(8080).
Express alternative: app.get('/path', (req,res)=>...); app.listen(3000).

## Async patterns
async/await over promises; try/catch around await. setTimeout(cb, ms) delays.
fs.promises.readFile(path,'utf8') for async file IO; never mix sync IO in hot paths.

## Testing
node:test — test('name', ()=>{ assert.strictEqual(a,b) }); run with node --test.
Hermetic tests: temp dirs (fs.mkdtemp), server on port 0, close in after().

## Debugging
SyntaxError messages carry line numbers. Unhandled promise rejections crash node >=15.
