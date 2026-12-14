/**
 * Temu 管理 ↔ Google Sheet: the listing sizes and weights.
 *
 * Paste this into the Temu选品 sheet: Extensions → Apps Script, replace the
 * code, set TOKEN below to a long random secret, then Deploy → New
 * deployment → Web app, "Execute as: Me", "Who has access: Anyone". Put the
 * web app URL and the same secret in the tool's Settings.
 *
 * It only touches two tabs, creating them if they're missing:
 *   Listing Specs     one row per listing (the source of truth)
 *   Listing Spec Log  one row per change
 * Every other tab and column is left alone.
 */

var TOKEN = 'CHANGE-ME-to-a-long-random-secret';

var SPECS = 'Listing Specs';
var LOG = 'Listing Spec Log';
var SPEC_HEADER = ['Key', '#', 'Temu SKU ID', 'Listing', 'ITEM NO.', 'L (in)', 'W (in)', 'H (in)',
                   'Weight lb', 'Weight oz', 'Total lb', 'Note', 'Updated', 'Updated by'];
var LOG_HEADER = ['Time', 'By', 'Key', '#', 'Listing', 'Field', 'Old', 'New'];

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function tab_(name, header) {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sh = ss.getSheetByName(name);
  if (!sh) {
    sh = ss.insertSheet(name);
    sh.getRange(1, 1, 1, header.length).setValues([header]).setFontWeight('bold');
    sh.setFrozenRows(1);
    // Keys and IDs stay text (a 15-digit Temu SKU ID would lose digits as a number).
    sh.getRange('A:C').setNumberFormat('@');
  }
  return sh;
}

function rows_() {
  var sh = tab_(SPECS, SPEC_HEADER);
  var values = sh.getDataRange().getValues();
  var head = values.shift();
  return values.filter(function (r) { return r[0] !== ''; }).map(function (r) {
    var o = {};
    head.forEach(function (h, i) { o[h] = r[i] instanceof Date ? r[i].toISOString() : r[i]; });
    return o;
  });
}

function doGet(e) {
  if (!e || !e.parameter || e.parameter.token !== TOKEN) return json_({ ok: false, error: 'bad token' });
  return json_({ ok: true, rows: rows_() });
}

/** POST {token, rows: [{Key, #, …}], log: [{Time, By, Key, …}]} — upsert rows by Key, append log. */
function doPost(e) {
  var body;
  try { body = JSON.parse(e.postData.contents); } catch (err) { return json_({ ok: false, error: 'bad json' }); }
  if (body.token !== TOKEN) return json_({ ok: false, error: 'bad token' });
  var lock = LockService.getDocumentLock();
  lock.waitLock(30000);
  try {
    var sh = tab_(SPECS, SPEC_HEADER);
    var data = sh.getDataRange().getValues();
    var at = {};
    for (var i = 1; i < data.length; i++) at[String(data[i][0])] = i + 1;
    var appended = [];
    (body.rows || []).forEach(function (row) {
      var line = SPEC_HEADER.map(function (h) { return row[h] === undefined || row[h] === null ? '' : row[h]; });
      var n = at[String(row.Key)];
      if (n) sh.getRange(n, 1, 1, line.length).setValues([line]);
      else appended.push(line);
    });
    if (appended.length) sh.getRange(sh.getLastRow() + 1, 1, appended.length, SPEC_HEADER.length).setValues(appended);
    var log = (body.log || []).map(function (r) {
      return LOG_HEADER.map(function (h) { return r[h] === undefined || r[h] === null ? '' : r[h]; });
    });
    if (log.length) {
      var lg = tab_(LOG, LOG_HEADER);
      lg.getRange(lg.getLastRow() + 1, 1, log.length, LOG_HEADER.length).setValues(log);
    }
    return json_({ ok: true, written: (body.rows || []).length, logged: log.length });
  } finally {
    lock.releaseLock();
  }
}
