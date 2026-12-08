'use strict';

const {run} = require('node:test');
const {tap} = require('node:test/reporters');
const stream = run({files: [__dirname + '/suite.cjs'], isolation: 'none'});
stream.on('test:fail', () => { process.exitCode = 1; });
stream.on('error', () => { process.exitCode = 2; });
stream.compose(tap).pipe(process.stdout);
