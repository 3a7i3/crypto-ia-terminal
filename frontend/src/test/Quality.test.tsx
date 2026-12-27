import {render,screen,fireEvent,cleanup,act} from '@testing-library/react';
import {it,expect,vi,afterEach} from 'vitest';
import {Quality,validQuality} from '../market/Quality';
const t=Date.now();
const live=Object.fromEntries(['BTC','ETH','SOL','XRP','DOGE','ADA','LINK'].map(a=>[a,{w:t-2000,e:t-(a==='ADA'?71000:10000),n:4,repeats:1}]));
const d={schema:'cat.quality/1',asof:t,live,hours:null};
afterEach(()=>{cleanup();vi.useRealTimers();vi.unstubAllGlobals()})
it('rejects future, stale, incoherent and incomplete observations',()=>{
 expect(validQuality(d,t)).toBe(true);
 expect(validQuality(d,t+30001)).toBe(false);
 expect(validQuality(d,t-6000)).toBe(false);
 expect(validQuality({...d,live:{}},t)).toBe(false);
 expect(validQuality({...d,live:{...live,BTC:{...live.BTC,e:t}}},t)).toBe(false);
});
it('single block, selection, expiration on outage',async()=>{
 vi.useFakeTimers();vi.setSystemTime(t);
 vi.stubGlobal('fetch',vi.fn().mockResolvedValue({ok:true,json:async()=>d}));
 await act(async()=>{render(<Quality symbol="BTC_USDT"/>)});
 expect(screen.getAllByRole('button').length).toBe(7);
 fireEvent.click(screen.getByRole('button',{name:/ADA/}));
 expect(screen.getByText('ADA-USDT-SWAP')).toBeTruthy();
 await act(async()=>{await vi.advanceTimersByTimeAsync(31000)});
 expect(screen.queryByText('ADA-USDT-SWAP')).toBeNull();
});
