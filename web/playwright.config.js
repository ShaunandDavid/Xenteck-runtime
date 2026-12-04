import {defineConfig} from '@playwright/test';
export default defineConfig({
  testDir:'./tests',
  fullyParallel:false,
  workers:1,
  use:{baseURL:'http://127.0.0.1:8876',browserName:'chromium'},
  webServer:[{
    command:'cd .. && uv run --locked --all-extras python scripts/console_fixture.py',
    url:'http://127.0.0.1:8876/console/',
    reuseExistingServer:false,
    timeout:30000,
  },{
    command:'cd .. && uv run --locked --all-extras python scripts/review_fixture.py',
    url:'http://127.0.0.1:8878/console/',
    reuseExistingServer:false,
    timeout:30000,
  }],
});
