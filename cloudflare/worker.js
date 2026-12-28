// Highrise Room Bot — Cloudflare Durable Object port of bot.py (core commands)
const RULES="1) Be kind. 2) No spam. 3) No hate. 4) Enjoy the music and have fun.";
export class BotRoomV4 {
  constructor(state,env){this.state=state;this.env=env;this.ws=null;this.myId=null;this.ownerId=null;this.roomName=null;this.rid=0;this.pending=new Map();this.lastChat=0;this.status="idle";this.lastError=null;this.seatStatus="unknown";this.outfit=null;this.inventory=null;this.debug={};this.botAnchor=null;this.username=null;this.outfitStatus="unknown";this.dressed=false;this.lastSeatTry=0;}
  async fetch(req){ const url=new URL(req.url); await this.ensure(); if(this.ws&&this.myId) await this.seatTick().catch(e=>{this.debug.tickError=String(e).slice(0,200)}); const q=await this.state.storage.get("queue")||[]; const np=await this.state.storage.get("nowPlaying")||null;
    const seat=await this.getSeat(); return Response.json({ok:true,bot:"DJ da Bot",username:this.username||this.env.HIGHRISE_BOT_USERNAME||"DJdaBot",role:"door guy",status:this.status,connected:!!this.ws,room:this.roomName,nowPlaying:np,queue:q.length,seat:{saved:!!seat,status:this.seatStatus,botSitting:!!(seat&&this.botAnchor&&this.botAnchor.entity_id===seat.entity_id&&this.botAnchor.anchor_ix===seat.anchor_ix)},missing:[!this.env.HIGHRISE_API_TOKEN&&"HIGHRISE_API_TOKEN",!this.env.HIGHRISE_ROOM_ID&&"HIGHRISE_ROOM_ID"].filter(Boolean),lastError:this.lastError,outfit:this.outfit,inventoryCount:this.inventory?this.inventory.length:null,inventoryIds:this.inventory?this.inventory.map(i=>i.id):null,outfitStatus:this.outfitStatus,debug:this.debug}); }
  async alarm(){ if(this.ws){ try{this.ws.send(JSON.stringify({_type:"KeepaliveRequest"}));}catch(e){this.ws=null;} if(this.ws&&this.myId) await this.seatTick().catch(e=>{this.lastError=String(e).slice(0,200)}); await this.state.storage.setAlarm(Date.now()+10000);} else { await this.ensure(); await this.state.storage.setAlarm(Date.now()+15000);} }
  async ensure(){ if(this.ws) return; if(!this.env.HIGHRISE_API_TOKEN||!this.env.HIGHRISE_ROOM_ID){this.status="waiting_for_room_id"; await this.state.storage.setAlarm(Date.now()+60000); return;}
    try{ this.status="connecting";
      const resp=await fetch("https://highrise.game/web/botapi?events=chat,tip_reaction,user_moved",{headers:{Upgrade:"websocket","room-id":this.env.HIGHRISE_ROOM_ID,"api-token":this.env.HIGHRISE_API_TOKEN,"user-agent":"highrise-room-bot/1.0 (official Highrise Bot API)"}});
      if(!resp.webSocket){ this.status="connect_failed"; this.lastError="HTTP "+resp.status; await this.state.storage.setAlarm(Date.now()+30000); return;}
      const ws=resp.webSocket; ws.accept(); this.ws=ws;
      ws.addEventListener("message",ev=>{ this.onFrame(ev.data).catch(e=>{this.lastError=String(e)}); });
      ws.addEventListener("close",()=>{this.ws=null;this.status="disconnected"; this.state.storage.setAlarm(Date.now()+5000);});
      ws.addEventListener("error",()=>{this.ws=null;this.status="error"; this.state.storage.setAlarm(Date.now()+5000);});
      await this.state.storage.setAlarm(Date.now()+10000);
    }catch(e){ this.status="connect_failed"; this.lastError=String(e).slice(0,200); await this.state.storage.setAlarm(Date.now()+30000);} }
  request(payload){ return new Promise((resolve,reject)=>{ if(!this.ws) return reject(new Error("not connected")); const rid=String(++this.rid); this.pending.set(rid,resolve); this.ws.send(JSON.stringify({...payload,rid})); setTimeout(()=>{if(this.pending.delete(rid))reject(new Error("timeout"))},10000); }); }
  async say(text,whisper=null){ text=text.replace(/\s+/g," ").slice(0,200); const wait=this.lastChat+1100-Date.now(); if(wait>0) await new Promise(r=>setTimeout(r,wait)); try{await this.request({_type:"ChatRequest",message:text,whisper_target_id:whisper});}catch(e){} this.lastChat=Date.now(); }
  async isStaff(user){ if(user.id===this.ownerId) return true; if((user.username||"").toLowerCase()==="markk") return true; try{const r=await this.request({_type:"GetRoomPrivilegeRequest",user_id:user.id}); return !!(r.content&&(r.content.designer||r.content.moderator));}catch(e){return false;} }
  async roomUsers(){ try{const r=await this.request({_type:"GetRoomUsersRequest"}); return (r.content||[]).map(e=>Array.isArray(e)?e[0]:e).filter(u=>u&&u.id);}catch(e){return[];} }
  async roomUsersWithPos(){ try{const r=await this.request({_type:"GetRoomUsersRequest"}); this.debug.roomUsersRaw={keys:Object.keys(r||{}),type:r&&r._type,contentType:Array.isArray(r&&r.content)?"array":typeof (r&&r.content),count:Array.isArray(r&&r.content)?r.content.length:null,first:Array.isArray(r&&r.content)&&r.content[0]?JSON.stringify(r.content[0]).slice(0,300):null}; return (r.content||[]).map(e=>Array.isArray(e)?{user:e[0],position:e[1]}:{user:e,position:null}).filter(x=>x.user&&x.user.id);}catch(e){this.debug.roomUsersError=String(e).slice(0,200);return[];} }
  isAnchor(pos){ return !!(pos&&pos.entity_id!==undefined&&pos.anchor_ix!==undefined); }
  sameAnchor(a,b){ return !!(a&&b&&a.entity_id===b.entity_id&&Number(a.anchor_ix)===Number(b.anchor_ix)); }
  async getSeat(){ if(this.env.HIGHRISE_SEAT_ENTITY_ID) return {entity_id:this.env.HIGHRISE_SEAT_ENTITY_ID,anchor_ix:Number(this.env.HIGHRISE_SEAT_ANCHOR_IX||0)}; return await this.state.storage.get("seat")||null; }
  async seatTick(force=false){ if(!this.ws||!this.myId) return; const now=Date.now(); if(!force&&now-this.lastSeatTry<15000) return; this.lastSeatTry=now;
    if(this.outfit===null){ try{const o=await this.request({_type:"GetUserOutfitRequest",user_id:this.myId}); this.outfit=(o.content&&o.content.outfit)||o.outfit||[];}catch(e){this.outfit=[];} try{const inv=await this.request({_type:"GetInventoryRequest"}); this.inventory=(inv.content&&inv.content.items)||inv.items||[];}catch(e){this.inventory=[];} }
    await this.dressTick().catch(e=>{this.outfitStatus="dress_failed:"+String(e).slice(0,120)}); const entries=await this.roomUsersWithPos(); this.debug.entries=entries.map(x=>({u:x.user.username,pos:x.position})); if(!entries.length){this.seatStatus="no_room_users";return;}
    const me=entries.find(x=>x.user.id===this.myId); if(me&&me.user.username)this.username=me.user.username; await this.dressTick().catch(e=>{this.outfitStatus="dress_failed:"+String(e).slice(0,120)}); this.botAnchor=this.isAnchor(me&&me.position)?me.position:null;
    let seat=await this.getSeat();
    if(!seat){ const owner=entries.find(x=>(x.user.id===this.ownerId||["markk","markklsstickz"].includes((x.user.username||"").toLowerCase()))&&this.isAnchor(x.position));
      if(owner){ seat={entity_id:owner.position.entity_id,anchor_ix:Number(owner.position.anchor_ix)}; await this.state.storage.put("seat",seat); this.seatStatus="captured_waiting_free"; }
      else { this.seatStatus="no_seat_saved"; return; } }
    if(this.sameAnchor(this.botAnchor,seat)){ this.seatStatus="sitting"; return; }
    const occupant=entries.find(x=>x.user.id!==this.myId&&this.sameAnchor(x.position,seat));
    if(occupant){ this.seatStatus="waiting_occupied"; return; }
    try{ const r=await this.request({_type:"AnchorHitRequest",anchor:seat}); if(r&&r._type==="Error") throw new Error(r.message||"anchor rejected"); this.seatStatus="sit_requested"; }
    catch(e){ this.seatStatus="sit_failed"; this.lastError=String(e).slice(0,200); } }
  async dressTick(){ if(this.dressed||!this.outfit||!this.outfit.length) return; this.dressed=true; let outfit=this.outfit.map(i=>({type:"clothing",amount:1,id:i.id,account_bound:!!i.account_bound,active_palette:(i.active_palette===null||i.active_palette===undefined)?0:i.active_palette}));
    const inv=(this.inventory||[]).map(i=>i.id).filter(Boolean);
    const sharp=inv.filter(id=>/suit|blazer|tux|formal|slack|dressshirt|button|security|bouncer|vest|tie-/i.test(id));
    for(const id of sharp){ const cat=id.split("-")[0]; const ix=outfit.findIndex(i=>i.id.split("-")[0]===cat); const item={type:"clothing",amount:1,id,account_bound:false,active_palette:0}; if(ix>=0)outfit[ix]=item; else outfit.push(item); }
    if(!outfit.some(i=>i.id.startsWith("watch-"))) outfit.push({type:"clothing",amount:1,id:"watch-n_room32019blackwatch",account_bound:false,active_palette:0});
    const r=await this.request({_type:"SetOutfitRequest",outfit}); if(r&&r._type==="Error") throw new Error(r.message||"set outfit rejected");
    try{const o=await this.request({_type:"GetUserOutfitRequest",user_id:this.myId}); this.outfit=(o.content&&o.content.outfit)||o.outfit||outfit;}catch(e){this.outfit=outfit;}
    this.outfitStatus=sharp.length?("sharp_inventory:"+sharp.join(",")):"default_plus_black_watch_no_sharp_items_in_inventory"; }
  async onFrame(data){ let f; try{f=JSON.parse(data);}catch(e){return;}
    if(f.rid&&this.pending.has(String(f.rid))){ this.pending.get(String(f.rid))(f); this.pending.delete(String(f.rid)); return; }
    if(f._type==="SessionMetadata"){ this.myId=f.user_id; this.ownerId=f.room_info&&f.room_info.owner_id; this.roomName=f.room_info&&f.room_info.room_name; this.debug.sessionKeys=Object.keys(f); this.debug.myIdMatchesBotId=!!(this.env.HIGHRISE_BOT_ID&&f.user_id===this.env.HIGHRISE_BOT_ID); if(f.username)this.username=f.username; this.status="connected"; this.lastSeatTry=0; await this.seatTick(true).catch(()=>{}); return; }
    if(f._type==="Error"){ this.lastError=f.message||"error"; if(this.ws)try{this.ws.close();}catch(e){} return; }
    if(f._type==="TipReactionEvent"&&f.receiver&&f.receiver.id===this.myId&&f.sender){ try{await this.request({_type:"ReactionRequest",reaction:"heart",target_user_id:f.sender.id});}catch(e){} await this.say("💖 Thank you @"+f.sender.username+" for the gift!"); return; }
    if(f._type==="UserMovedEvent"&&f.user){ if(f.user.id===this.myId) this.botAnchor=this.isAnchor(f.position)?f.position:null; await this.seatTick().catch(()=>{}); return; }
    if(f._type!=="ChatEvent"||!f.user||f.whisper||f.user.id===this.myId) return;
    const user=f.user, text=(f.message||"").trim(); if(!text.startsWith("!")) return;
    const parts=text.slice(1).trim().split(/\s+/); const cmd=(parts.shift()||"").toLowerCase(); const args=parts.join(" ");
    let q=await this.state.storage.get("queue")||[]; let np=await this.state.storage.get("nowPlaying")||null;
    const save=async()=>{await this.state.storage.put("queue",q); await this.state.storage.put("nowPlaying",np);};
    if(cmd==="help") await this.say("🚪 DJ da Bot at the door. Commands: !queue !request <song> !next !voteskip !tip @user !thanks @user !rules");
    else if(cmd==="rules") await this.say("📜 Room rules: "+RULES);
    else if(cmd==="request"){ if(!args) await this.say("Type !request <song>",user.id); else if(q.length>=25) await this.say("Queue is full right now."); else {q.push({song:args.slice(0,80),username:user.username,user_id:user.id}); await save(); await this.say("🎵 Added #"+q.length+": "+args+" — @"+user.username);} }
    else if(cmd==="queue") await this.say("🎧 Now playing: "+(np||"nothing set yet")+(q.length?" | Up next: "+q.slice(0,5).map((x,i)=>(i+1)+". "+x.song).join("; "):" | Queue empty. Use !request <song>"));
    else if(cmd==="next") await this.say(q.length?"⏭️ Up next: "+q[0].song+" — @"+q[0].username:"Nothing queued. Use !request <song>");
    else if(cmd==="voteskip"){ if(!np){await this.say("Nothing playing.",user.id);} else { let v=await this.state.storage.get("vote")||{track:np,voters:[]}; if(v.track!==np)v={track:np,voters:[]}; if(!v.voters.includes(user.id))v.voters.push(user.id); await this.state.storage.put("vote",v); const users=await this.roomUsers(); const eligible=Math.max(1,users.filter(u=>u.id!==this.myId).length); const need=Math.max(1,Math.min(eligible,Math.max(2,Math.ceil(eligible/2)))); if(v.voters.length>=need){await this.state.storage.delete("vote"); await this.say('🗳️ Vote passed to skip "'+np+'". DJ, please skip it!');} else await this.say("🗳️ Skip vote: "+v.voters.length+"/"+need);} }
    else if(cmd==="tip"||cmd==="thanks"){ const name=(args.split(" ")[0]||"").replace("@",""); const users=await this.roomUsers(); const t=users.find(u=>(u.username||"").toLowerCase()===name.toLowerCase()); if(!t) await this.say("I don't see @"+name+" here.",user.id); else {try{await this.request({_type:"ReactionRequest",reaction:"heart",target_user_id:t.id});}catch(e){} await this.say("💝 @"+user.username+(cmd==="tip"?" tipped @":" says thanks to @")+t.username+"!");} }
    else if(["nowplaying","skip","remove","clearqueue","shoutout","mute","kick","ban","seat","sit","seatclear","dress"].includes(cmd)){
      if(!await this.isStaff(user)){ await this.say("Only room staff can use that.",user.id); return; }
      if(cmd==="seat"){ await this.dressTick().catch(e=>{this.outfitStatus="dress_failed:"+String(e).slice(0,120)}); const entries=await this.roomUsersWithPos(); const me=entries.find(x=>x.user.id===user.id); if(!this.isAnchor(me&&me.position)){ await this.say("Sit in the DJ seat first, then type !seat.",user.id); } else { await this.state.storage.put("seat",{entity_id:me.position.entity_id,anchor_ix:Number(me.position.anchor_ix)}); this.seatStatus="captured_waiting_free"; await this.say("💺 DJ da Bot seat saved. Move off it and I will sit there."); } }
      else if(cmd==="sit"){ this.lastSeatTry=0; await this.seatTick(true); await this.say(this.seatStatus==="sitting"?"💺 Already in my door seat.":this.seatStatus==="waiting_occupied"?"💺 Seat is taken right now — I will grab it when it frees up.":this.seatStatus==="no_seat_saved"?"No DJ da Bot seat saved yet. Sit in it and type !seat.":"💺 Heading to my door seat."); }
      else if(cmd==="seatclear"){ await this.state.storage.delete("seat"); this.seatStatus="no_seat_saved"; await this.say("Door seat cleared.",user.id); }
      else if(cmd==="dress"){ this.outfit=null; await this.seatTick(true); await this.say("🚪 DJ da Bot door-guy fit: "+this.outfitStatus+" wearing "+(this.outfit?this.outfit.length:0)+" items, "+(this.inventory?this.inventory.length:0)+" in inventory. Sharp suit needs items in my inventory first.",user.id); }
      else if(cmd==="nowplaying"){ np=args.slice(0,80); await save(); await this.say("🎧 NOW PLAYING: "+np); }
      else if(cmd==="skip"){ const n=q.shift(); np=n?n.song:null; await save(); await this.say(n?"⏭️ Now playing: "+n.song+" — @"+n.username:"⏭️ Queue empty."); }
      else if(cmd==="remove"){ const n=parseInt(args); if(n>=1&&n<=q.length){const r=q.splice(n-1,1)[0]; await save(); await this.say('🗑️ Removed "'+r.song+'"');} }
      else if(cmd==="clearqueue"){ const c=q.length; q=[]; await save(); await this.say("🗑️ Queue cleared ("+c+")"); }
      else if(cmd==="shoutout") await this.say("📣 SHOUTOUT from @"+user.username+": "+args);
      else { const name=(args.split(" ")[0]||"").replace("@",""); const users=await this.roomUsers(); const t=users.find(u=>(u.username||"").toLowerCase()===name.toLowerCase()); if(!t||t.id===this.ownerId){await this.say("Can't moderate that user.",user.id); return;} const payload={_type:"ModerateRoomRequest",user_id:t.id,moderation_action:cmd}; if(cmd==="mute")payload.action_length=(parseInt(args.split(" ")[1])||10)*60; try{await this.request(payload); await this.say("Done: "+cmd+" @"+t.username);}catch(e){await this.say("Could not "+cmd+" @"+t.username);} }
    }
  }
}
export { BotRoomV4 as BotRoom, BotRoomV4 as BotRoomV2, BotRoomV4 as BotRoomV3 };
export default {
  async fetch(req,env){ const id=env.BOT.idFromName("main"); return env.BOT.get(id).fetch(req); },
  async scheduled(event,env,ctx){ const id=env.BOT.idFromName("main"); ctx.waitUntil(env.BOT.get(id).fetch("https://bot/health")); }
};
