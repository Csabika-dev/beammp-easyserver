// The website demo (1.27): the real dashboard with mock.js answering its calls. build.mjs bundles this file
// into docs/demo/index.html. mock.js must come first: ES modules run in import order.
import "./mock.js";
import "../src/main.jsx";
