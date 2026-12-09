// Teste ponta a ponta da versão web (Playwright + Chrome). Usa SOMENTE dados fictícios.
// Uso: BCK_E2E_KIKO=senha BCK_E2E_ROMARIO=senha node tests/e2e/web-e2e.js (servidor de teste em https://localhost).
const { chromium, devices } = require('playwright');
const BASE = 'https://localhost/';
const rl = (n) => Array.from({length:n}, () => 'bcdfghjklmnpqrstvwxz'[Math.floor(Math.random()*20)] + 'aeiou'[Math.floor(Math.random()*5)]).join('');
const NAME = 'Cli' + rl(3) + ' ' + rl(4) + ' Teste';
const log = (...a) => console.log('•', ...a);
(async () => {
  const browser = await chromium.launch({ executablePath: '/usr/bin/google-chrome', args: ['--no-sandbox'] });
  const errors = [];
  async function open(name, user, pass, opts = {}) {
    const ctx = await browser.newContext({ ignoreHTTPSErrors: true, acceptDownloads: true, viewport: { width: 1366, height: 900 }, ...opts });
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(`[${name}] pageerror: ${e.message}`));
    page.on('console', m => { if (m.type() === 'error' && !/SSL certificate/.test(m.text())) errors.push(`[${name}] ${m.text()}`); });
    await page.goto(BASE);
    await page.fill('input[name=username]', user);
    await page.fill('input[name=password]', pass);
    await page.click('button[type=submit]');
    await page.waitForSelector('.shell');
    await page.waitForSelector('.conn .dot.ok', { timeout: 15000 });
    return { ctx, page };
  }
  global.P = null;
  const K = await open('kiko', 'kiko', process.env.BCK_E2E_KIKO);
  const R = await open('romario', 'romario', process.env.BCK_E2E_ROMARIO, { ...devices['iPhone 13'] });
  const p = K.page; global.P = p;
  log('dois administradores conectados e sincronizados');

  // cliente novo
  await p.goto(BASE + '#/clientes');
  await p.click('text=Novo cliente');
  await p.fill('input[name=full_name]', NAME);
  await p.fill('input[name=phone]', '3599' + String(Date.now()).slice(-7));
  await p.check('input[name=whatsapp_consent]');
  await p.fill('input[name=consent_source]', 'Autorizou no atendimento (teste)');
  await p.click('.modal >> text=Cadastrar cliente');
  await p.waitForURL(/#\/clientes\/[\w-]+$/);
  const clientUrl = p.url();
  log('cliente criado', clientUrl.split('/').pop());
  // duplicidade
  await p.goto(BASE + '#/clientes');
  await p.click('text=Novo cliente');
  await p.fill('input[name=full_name]', NAME);
  await p.click('.modal >> text=Cadastrar cliente');
  await p.waitForSelector('.modal >> text=Encontramos clientes parecidos');
  log('aviso de possível duplicidade exibido');
  await p.keyboard.press('Escape');

  // contrato com juros acima do teto -> aviso
  await p.goto(clientUrl);
  await p.click('text=Novo contrato');
  await p.waitForURL(/contratos\/novo/);
  await p.fill('input[name=principal]', '1.200,00');
  await p.selectOption('select[name=interest_mode]', 'simple_monthly');
  await p.fill('input[name=monthly_rate]', '5');
  await p.fill('input[name=installments_count]', '3');
  await p.fill('textarea[name=terms]', 'Contrato fictício de teste, pagamento mensal via Pix.');
  await p.click('text=Calcular prévia');
  await p.waitForSelector('text=CONFERÊNCIA JURÍDICA');
  log('prévia acima do teto mostra aviso de conferência jurídica');
  await p.fill('input[name=monthly_rate]', '1');
  await p.click('text=Calcular prévia');
  await p.waitForSelector('.notice.bad', { state: 'detached' }).catch(() => {});
  const total = await p.textContent('.kpi .value');
  log('prévia 1% a.m.:', total);
  await p.screenshot({ path: './e2e-out-e2e-novo-contrato.png', fullPage: true });
  await p.click('text=Salvar contrato');
  await p.waitForURL(/contratos\/(?!novo)[\w-]+$/);
  log('contrato salvo', await p.textContent('h1'));

  // pagamento parcial com idempotência: simula queda de rede na 1ª tentativa
  await p.click('text=Registrar pagamento');
  await p.fill('.modal input[inputmode=decimal]', '150,00');
  let dropped = false;
  await p.route('**/api/contracts/*/payments', async (route) => {
    if (!dropped) { dropped = true; const resp = await route.fetch(); log('servidor gravou a 1ª tentativa:', resp.status(), '— resposta "perdida"'); return route.abort('connectionreset'); }
    return route.continue();
  });
  await p.click('.modal button:has-text("Confirmar pagamento")');
  await p.waitForSelector('.modal >> text=A conexão caiu');
  log('mensagem de queda exibida; tentando de novo com a mesma chave');
  await p.click('.modal button:has-text("Confirmar pagamento")');
  await p.waitForTimeout(2500);
  if (await p.locator('.modal-back').count()) { console.log('MODAL AINDA ABERTO:', await p.textContent('.modal-body')); await p.screenshot({ path: './e2e-out-fail.png' }); }
  await p.waitForSelector('.modal-back', { state: 'detached' });
  await p.unroute('**/api/contracts/*/payments');
  await p.waitForTimeout(800);
  const rows = await p.locator('text=/^nº \\d+$/').count();
  log('recibos listados no contrato após retry:', rows);
  await p.screenshot({ path: './e2e-out-e2e-contrato.png', fullPage: true });

  // sincronização: romario deve ver o pagamento sem recarregar
  await R.page.goto(BASE + '#/pagamentos');
  await R.page.waitForTimeout(1000);
  const before = await R.page.locator('tbody tr').count();
  await p.click('text=Registrar pagamento');
  await p.fill('.modal input[inputmode=decimal]', '50,00');
  await p.click('.modal button:has-text("Confirmar pagamento")');
  await p.waitForSelector('.modal-back', { state: 'detached' });
  await R.page.waitForSelector('.toast >> text=Kiko atualizou', { timeout: 8000 });
  await R.page.waitForTimeout(1200);
  const after = await R.page.locator('tbody tr').count();
  log(`romario recebeu aviso em tempo real; linhas de pagamentos ${before} → ${after}`);
  await R.page.screenshot({ path: './e2e-out-e2e-romario-sync.png', fullPage: true });

  // recibo PDF
  await p.locator('button:has-text("Recibo")').first().click();
  const [dl] = await Promise.all([p.waitForEvent('download'), p.click('.modal >> text=PDF')]);
  log('recibo baixado:', dl.suggestedFilename());
  await p.keyboard.press('Escape');

  // privacidade
  await p.click('button[aria-label="Ocultar valores"]');
  const hidden = await p.evaluate(() => document.body.classList.contains('hide-values'));
  await p.screenshot({ path: './e2e-out-e2e-privacidade.png' });
  await p.click('button[aria-label="Ocultar valores"]');
  log('modo privacidade:', hidden);

  // tema claro
  await p.click('button[aria-label="Alternar tema"]');
  await p.goto(BASE + '#/');
  await p.waitForTimeout(1200);
  await p.screenshot({ path: './e2e-out-e2e-claro.png', fullPage: true });
  await p.click('button[aria-label="Alternar tema"]');

  // agenda
  await p.goto(BASE + '#/agenda');
  await p.click('text=Novo compromisso');
  await p.fill('.modal input >> nth=0', 'Conferir comprovantes (teste)');
  await p.click('.modal >> text=Salvar');
  await p.waitForSelector('.cal .ev >> text=Conferir comprovantes');
  log('compromisso criado na agenda');

  // mensagem bloqueada (sem contrato) e liberada
  await p.goto(BASE + '#/mensagens');
  await p.fill('input[type=search] >> nth=1', 'Infra');
  await p.click('.list .row.btn >> nth=0');
  await p.click('text=Pré-visualizar');
  await p.waitForSelector('text=Envio bloqueado');
  log('mensagem para cliente sem autorização: bloqueada');

  // importação
  await p.goto(BASE + '#/importacoes');
  await p.setInputFiles('input[type=file]', require('path').join(__dirname, 'legado-ficticio.csv'));
  await p.click('text=Enviar para análise');
  await p.waitForSelector('text=Aprovar linhas sem problemas', { timeout: 60000 });
  log('lote analisado pelo worker');
  await p.screenshot({ path: './e2e-out-e2e-importacao.png', fullPage: true });
  await p.click('text=Aprovar linhas sem problemas');
  await p.waitForTimeout(800);
  await p.click('text=Importar aprovadas');
  await p.click('.modal >> button:has-text("Importar")');
  await p.waitForSelector('text=/registro\\(s\\) em conferência/');
  log('importação confirmada');
  await p.goto(BASE + '#/conferencia');
  await p.waitForSelector('tbody tr');
  log('registros na conferência:', await p.locator('tbody tr').count());
  await p.locator('tbody tr').first().click();
  await p.fill('.modal textarea', 'Conferido com a planilha original (teste)');
  await p.click('.modal >> button:has-text("Validar")');
  await p.waitForSelector('.modal-back', { state: 'detached' });
  log('registro validado');

  // configurações
  for (const t of ['Segurança', 'Administradores', 'Notificações', 'Empresa', 'Backups', 'Sistema', 'Auditoria']) {
    await p.goto(BASE + '#/configuracoes');
    await p.click(`.tabs >> text=${t}`);
    await p.waitForTimeout(700);
    await p.screenshot({ path: `./e2e-out-e2e-config-${t}.png`, fullPage: true });
  }
  log('todas as abas de configurações abriram');
  // busca global
  await p.fill('.topbar .search input', NAME.split(' ')[0]);
  await p.keyboard.press('Enter');
  await p.waitForSelector('text=/Clientes \\(\\d+\\)/');
  log('busca global ok');

  console.log(errors.length ? 'ERROS:\n' + errors.join('\n') : 'SEM ERROS DE JAVASCRIPT');
  await browser.close();
})().catch(async e => { console.error('FALHOU:', e.message.split('\n').slice(0,3).join(' | ')); if (global.P) await global.P.screenshot({ path: './e2e-out-fail.png' }); process.exit(1); });
