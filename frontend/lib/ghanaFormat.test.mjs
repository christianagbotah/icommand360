import assert from "node:assert/strict";
import {test} from "node:test";
import {formatMoney,ghanaInput,ghanaInputToUtc} from "./ghanaFormat.ts";
test("decimal display is exact for server strings and preserves currency",()=>{
 assert.equal(formatMoney("1234567890123456.78"),"₵1,234,567,890,123,456.78");
 assert.equal(formatMoney("-1000.5"),"−₵1,000.50");
 assert.equal(formatMoney("12.34","USD"),"USD 12.34");
 assert.equal(formatMoney(1234.5),"₵1,234.50");
 assert.equal(formatMoney("0"),"₵0.00");
 assert.equal(formatMoney(null),"—");assert.equal(formatMoney("NaN"),"—");
});
test("Ghana civil inputs always become exact UTC regardless of browser timezone",()=>{
 assert.equal(ghanaInputToUtc("2026-11-28T08:45"),"2026-11-28T08:45:00.000Z");
 assert.equal(ghanaInputToUtc("2026-11-28T08:45:01.2"),"2026-11-28T08:45:01.200Z");
 assert.equal(ghanaInput("2026-11-28T11:45:00+03:00"),"2026-11-28T08:45");
});
test("invalid calendar dates and missing timezone fail closed",()=>{
 for(const value of ["2026-02-30T08:00","2026-11-28T24:00","2026-11-28T08:00Z","2026-11-28",""])assert.equal(ghanaInputToUtc(value),null,value);
 assert.equal(ghanaInput("2026-11-28T08:00"),"");
 assert.equal(formatMoney("1.234"),"—");
});

test("Ghana cedi boundaries, exact strings and negative zero",()=>{
 assert.equal(formatMoney("9999999999999.99"),"₵9,999,999,999,999.99");
 assert.equal(formatMoney("-0.00"),"₵0.00");
 assert.equal(formatMoney("1.2"),"₵1.20");
 assert.equal(formatMoney("1,200.00"),"—");
 assert.equal(formatMoney("1.23",""),"—");
 assert.equal(formatMoney("0.25","EUR"),"EUR 0.25");
});
