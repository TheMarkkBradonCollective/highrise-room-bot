// Highrise Room Bot — Cloudflare Durable Object port of bot.py (core commands)
const RULES="1) Be kind. 2) No spam. 3) No hate. 4) Enjoy the music and have fun.";
export class BotRoom {
  constructor(state,env){this.state=state;this.env=env;this.ws=null;this.myId=null;this.ownerId=null;this.roomName=null;this.rid=0;this.pending=new Map();this.lastChat=0;this.status="idle";this.lastError=null;}
  async fetch(req){ const url=new URL(req.url); await this.ensure(); const q=await this.state.storage.get("queue")||[]; const np=await this.state.storage.get("nowPlaying")||null;
    return Response.json({ok:true,bot:"StickzDJBot",status:this.status,connected:!!this.ws,room:this.roomName,nowPlaying:np,queue:q.length,missing:[!this.env.HIGHRISE_API_TOKEN&&"HIGHRISE_API_TOKEN",!this.env.HIGHRISE_ROOM_ID&&"HIGHRISE_ROOM_ID"].filter(Boolean),lastError:this.lastError}); }
  async alarm(){ if(this.ws){ try{this.ws.send(JSON.stringify({_type:"KeepaliveRequest"}));}catch(e){this.ws=null;} await this.state.storage.setAlarm(Date.now()+10000);} else { await this.ensure(); await this.state.storage.setAlarm(Date.now()+15000);} }
  async ensure(){ if(this.ws) return; if(!this.env.HIGHRISE_API_TOKEN||!this.env.HIGHRISE_ROOM_ID){this.status="waiting_for_room_id"; await this.state.storage.setAlarm(Date.now()+60000); return;}
    try{ this.status="connecting";
      const resp=await fetch("https://highrise.game/web/botapi?events=chat,tip_reaction",{headers:{Upgrade:"websocket","room-id":this.env.HIGHRISE_ROOM_ID,"api-token":this.env.HIGHRISE_API_TOKEN,"user-agent":"highrise-room-bot/1.0 (official Highrise Bot API)"}});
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
  async onFrame(data){ let f; try{f=JSON.parse(data);}catch(e){return;}
    if(f.rid&&this.pending.has(String(f.rid))){ this.pending.get(String(f.rid))(f); this.pending.delete(String(f.rid)); return; }
    if(f._type==="SessionMetadata"){ this.myId=f.user_id; this.ownerId=f.room_info&&f.room_info.owner_id; this.roomName=f.room_info&&f.room_info.room_name; this.status="connected"; return; }
    if(f._type==="Error"){ this.lastError=f.message||"error"; if(this.ws)try{this.ws.close();}catch(e){} return; }
    if(f._type==="TipReactionEvent"&&f.receiver&&f.receiver.id===this.myId&&f.sender){ try{await this.request({_type:"ReactionRequest",reaction:"heart",target_user_id:f.sender.id});}catch(e){} await this.say("💖 Thank you @"+f.sender.username+" for the gift!"); return; }
    if(f._type!=="ChatEvent"||!f.user||f.whisper||f.user.id===this.myId) return;
    const user=f.user, text=(f.message||"").trim(); if(!text.startsWith("!")) return;
    const parts=text.slice(1).trim().split(/\s+/); const cmd=(parts.shift()||"").toLowerCase(); const args=parts.join(" ");
    let q=await this.state.storage.get("queue")||[]; let np=await this.state.storage.get("nowPlaying")||null;
    const save=async()=>{await this.state.storage.put("queue",q); await this.state.storage.put("nowPlaying",np);};
    if(cmd==="help") await this.say("Commands: !queue !request <song> !next !voteskip !tip @user !thanks @user !rules");
    else if(cmd==="rules") await this.say("📜 Room rules: "+RULES);
    else if(cmd==="request"){ if(!args) await this.say("Type !request <song>",user.id); else if(q.length>=25) await this.say("Queue is full right now."); else {q.push({song:args.slice(0,80),username:user.username,user_id:user.id}); await save(); await this.say("🎵 Added #"+q.length+": "+args+" — @"+user.username);} }
    else if(cmd==="queue") await this.say("🎧 Now playing: "+(np||"nothing set yet")+(q.length?" | Up next: "+q.slice(0,5).map((x,i)=>(i+1)+". "+x.song).join("; "):" | Queue empty. Use !request <song>"));
    else if(cmd==="next") await this.say(q.length?"⏭️ Up next: "+q[0].song+" — @"+q[0].username:"Nothing queued. Use !request <song>");
    else if(cmd==="voteskip"){ if(!np){await this.say("Nothing playing.",user.id);} else { let v=await this.state.storage.get("vote")||{track:np,voters:[]}; if(v.track!==np)v={track:np,voters:[]}; if(!v.voters.includes(user.id))v.voters.push(user.id); await this.state.storage.put("vote",v); const users=await this.roomUsers(); const eligible=Math.max(1,users.filter(u=>u.id!==this.myId).length); const need=Math.max(1,Math.min(eligible,Math.max(2,Math.ceil(eligible/2)))); if(v.voters.length>=need){await this.state.storage.delete("vote"); await this.say('🗳️ Vote passed to skip "'+np+'". DJ, please skip it!');} else await this.say("🗳️ Skip vote: "+v.voters.length+"/"+need);} }
    else if(cmd==="tip"||cmd==="thanks"){ const name=(args.split(" ")[0]||"").replace("@",""); const users=await this.roomUsers(); const t=users.find(u=>(u.username||"").toLowerCase()===name.toLowerCase()); if(!t) await this.say("I don't see @"+name+" here.",user.id); else {try{await this.request({_type:"ReactionRequest",reaction:"heart",target_user_id:t.id});}catch(e){} await this.say("💝 @"+user.username+(cmd==="tip"?" tipped @":" says thanks to @")+t.username+"!");} }
    else if(["nowplaying","skip","remove","clearqueue","shoutout","mute","kick","ban"].includes(cmd)){
      if(!await this.isStaff(user)){ await this.say("Only room staff can use that.",user.id); return; }
      if(cmd==="nowplaying"){ np=args.slice(0,80); await save(); await this.say("🎧 NOW PLAYING: "+np); }
      else if(cmd==="skip"){ const n=q.shift(); np=n?n.song:null; await save(); await this.say(n?"⏭️ Now playing: "+n.song+" — @"+n.username:"⏭️ Queue empty."); }
      else if(cmd==="remove"){ const n=parseInt(args); if(n>=1&&n<=q.length){const r=q.splice(n-1,1)[0]; await save(); await this.say('🗑️ Removed "'+r.song+'"');} }
      else if(cmd==="clearqueue"){ const c=q.length; q=[]; await save(); await this.say("🗑️ Queue cleared ("+c+")"); }
      else if(cmd==="shoutout") await this.say("📣 SHOUTOUT from @"+user.username+": "+args);
      else { const name=(args.split(" ")[0]||"").replace("@",""); const users=await this.roomUsers(); const t=users.find(u=>(u.username||"").toLowerCase()===name.toLowerCase()); if(!t||t.id===this.ownerId){await this.say("Can't moderate that user.",user.id); return;} const payload={_type:"ModerateRoomRequest",user_id:t.id,moderation_action:cmd}; if(cmd==="mute")payload.action_length=(parseInt(args.split(" ")[1])||10)*60; try{await this.request(payload); await this.say("Done: "+cmd+" @"+t.username);}catch(e){await this.say("Could not "+cmd+" @"+t.username);} }
    }
  }
}
export default {
  async fetch(req,env){ const id=env.BOT.idFromName("main"); return env.BOT.get(id).fetch(req); },
  async scheduled(event,env,ctx){ const id=env.BOT.idFromName("main"); ctx.waitUntil(env.BOT.get(id).fetch("https://bot/health")); }
};
