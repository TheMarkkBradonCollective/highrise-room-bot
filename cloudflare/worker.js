// Highrise Room Bot — Cloudflare Durable Object. DJ da Bot, door guy.
const RULES="1) Be kind. 2) No spam. 3) No hate. 4) Enjoy the music and have fun.";
const STAFF_NAMES=["markk","markklsstickz","stickzcoder.lua","stickzcoder"];
const EMOTES={"hello":"emote-hello","wave":"emote-hello","tired":"emote-tired","angry":"emoji-angry","thumbsup":"emoji-thumbsup","thumbs-up":"emoji-thumbsup","macarena":"dance-macarena","dance":"dance-macarena"};
const DRESS={shirt:"shirt-n_flashysuit",pants:"pants-n_starteritems2019cuffedjeansblack",shoes:"shoes-n_room12019bootsblack",glasses:"glasses-n_room32019shieldsunglassesblack",watch:"watch-n_room32019blackwatch"};
export class BotRoomV9{
 constructor(state,env){this.state=state;this.env=env;this.ws=null;this.gen=0;this.connecting=null;this.myId=null;this.ownerId=null;this.roomName=null;this.rid=0;this.pending=new Map();this.lastChat=0;this.status="idle";this.lastError=null;this.seatStatus="unknown";this.outfit=null;this.inventory=null;this.debug={};this.botAnchor=null;this.botPos=null;this.username=null;this.outfitStatus="unknown";this.dressed=false;this.lastTick=0;this.backoffUntil=0;this.positions=new Map();this.staffCache=new Map();this.roam={on:true,step:0,nextAt:0,current:"starting"};this.mode="roam";this.roomId=null;this.homeRoomId=null;this.follow=true;this.returnHomeAt=0;this.followPoll={enabled:true,intervalSec:60,lastAt:0,lastResult:"not_run_yet",method:"dm_invite_poll+current_room_presence+webapi_probe",ownerPresent:null,ownerSeenAt:0,ownerAbsentSince:0,activeSince:Date.now(),conversationsChecked:0,messagesChecked:0,lastInviteRoomId:null,webapi:{lastAt:0,status:"not_probed",rooms:{}}};this.polling=false;this.reqChain=Promise.resolve();this.lastReqAt=0;this.cmdAt=new Map();this.lastWelcomeAt=0;this.lastTipAt=0;this.connectFails=0;this.dmDebug={conversationsJoined:0,conversationsNotJoined:0,conversationsChecked:0,messagesChecked:0,lastCommand:null,lastResult:"not_run_yet",lastError:null,lastAt:0};this.compliance={requestSpacingMs:1100,chatSpacingMs:2000,dmPollSec:60,webapiProbe:false,publicMoveEndpoints:"admin_token_required"};}
 async fetch(req){const url=new URL(req.url);if(!(await this.state.storage.get("rooms"))){await this.state.storage.put("rooms",[{id:"6ab93ab037ea12434427389f",name:"Markk room 2"},{id:"6b2ef2a69ac738a910962722",name:"Markk room 3"},{id:"6b2e2c3393a70aeea86ca3c4",name:"Markk room 4"},{id:"6add8e6bf27eae06f640bd43",name:"Markk room 5"},{id:"6acd5a8d35819bdb9e0918fa",name:"Markk room 6"},{id:"6ace06b51402ab089c59e864",name:"Markk room 7"}])}this.homeRoomId=this.env.HIGHRISE_ROOM_ID;if(!this.roomId)this.roomId=await this.state.storage.get("activeRoomId")||this.homeRoomId;
  if(url.pathname==="/rooms"||url.pathname==="/move"||url.pathname==="/home"){if(req.method!=="GET"&&(!this.env.ADMIN_TOKEN||req.headers.get("x-admin-token")!==this.env.ADMIN_TOKEN))return Response.json({ok:false,error:"admin token required"},{status:403});let body={};try{body=await req.json()}catch(e){}
   let rooms=await this.state.storage.get("rooms")||[];
   const parseRoom=v=>{if(!v)return null;v=String(v);let m=v.match(/ownedRoomId=([a-f0-9]{24})/i)||v.match(/[?&]id=([a-f0-9]{24})/i)||v.match(/^([a-f0-9]{24})$/i);return m?m[1]:null};
   if(url.pathname==="/rooms"&&req.method==="POST"){const id=parseRoom(body.room||body.link||body.id);if(!id)return Response.json({ok:false,error:"paste room share link or 24-char room id"},{status:400});
     if(!rooms.some(r=>r.id===id))rooms.push({id,name:body.name||"mod room",addedAt:Date.now()});await this.state.storage.put("rooms",rooms);
     if(body.move)await this.moveRoom(id);return Response.json({ok:true,rooms,activeRoomId:this.roomId,homeRoomId:this.homeRoomId,follow:this.follow,note:"One bot session only (Multilogin) - bot moves, not simultaneous."})}
   if(url.pathname==="/rooms"&&req.method==="DELETE"){const id=parseRoom(body.room||body.link||body.id);rooms=rooms.filter(r=>r.id!==id);await this.state.storage.put("rooms",rooms);return Response.json({ok:true,rooms,activeRoomId:this.roomId})}
   if(url.pathname==="/move"){const id=parseRoom(body.room||body.link||body.id);if(!id)return Response.json({ok:false,error:"room link/id needed"},{status:400});
     if(!rooms.some(r=>r.id===id)){rooms.push({id,name:body.name||"mod room",addedAt:Date.now()});await this.state.storage.put("rooms",rooms)}
     await this.moveRoom(id);return Response.json({ok:true,movingTo:id,rooms})}
   if(url.pathname==="/home"){await this.moveRoom(this.homeRoomId);return Response.json({ok:true,movingTo:"home"})}
   return Response.json({ok:true,rooms,activeRoomId:this.roomId,homeRoomId:this.homeRoomId,room:this.roomName,follow:this.follow,note:"POST /rooms {link,move:true} to add+follow; POST /home to return. One session only."})}
  await this.ensure();await this.tick().catch(e=>{this.debug.tickError=String(e).slice(0,200)});
  const q=await this.state.storage.get("queue")||[];const seat=await this.getSeat();const spots=await this.state.storage.get("spots")||{};const anchors=await this.state.storage.get("anchors")||[];
  return Response.json({ok:true,bot:"DJ da Bot",username:this.username||this.env.HIGHRISE_BOT_USERNAME||"DJdaBot",role:"door guy",status:this.status,connected:!!this.ws&&this.status==="connected",room:this.roomName,queue:q.length,mode:this.mode,roam:this.roam,seat:{saved:!!seat,seat,status:this.seatStatus,botSitting:!!(seat&&this.sameAnchor(this.botAnchor,seat))},spots,anchorsSeen:anchors.length,botPos:this.botPos,botAnchor:this.botAnchor,usersCachedCount:this.positions.size,missing:[!this.env.HIGHRISE_API_TOKEN&&"HIGHRISE_API_TOKEN",!this.env.HIGHRISE_ROOM_ID&&"HIGHRISE_ROOM_ID"].filter(Boolean),lastError:this.lastError,outfit:this.outfit,inventoryCount:this.inventory?this.inventory.length:null,outfitStatus:this.outfitStatus,roomsCount:(await this.state.storage.get("rooms")||[]).length,activeRoomId:this.roomId,homeRoomId:this.homeRoomId,follow:this.follow,followPoll:this.followPoll,dm:this.dmDebug,commands:["!joinroom <link>","!leaveroom","!home","!rooms","!roam","!stop","!dance","!door","!bar","!sit","!seat","!help","!rules","!queue","!request <song>","!emote <name>","!emotes","!tp <user> [door|bar|dance|me] (staff)"],compliance:this.compliance,debug:{myIdMatchesBotId:!!this.debug.myIdMatchesBotId,roomUsersCount:this.debug.roomUsersCount||0,lastEmote:this.debug.lastEmote||null}});}
 async alarm(){try{await this.pollFollow().catch(e=>{this.followPoll.lastResult="poll_error:"+String(e).slice(0,140)});if(this.ws){try{this.ws.send(JSON.stringify({_type:"KeepaliveRequest"}))}catch(e){this.ws=null}}if(!this.ws)await this.ensure();await this.tick();}catch(e){this.lastError=String(e).slice(0,200)}await this.state.storage.setAlarm(Date.now()+15000);}
 async ensure(){if(this.ws||this.connecting)return this.connecting;if(Date.now()<this.backoffUntil){this.status="backoff_multilogin";return}
  if(!this.env.HIGHRISE_API_TOKEN||!this.env.HIGHRISE_ROOM_ID){this.status="waiting_for_room_id";await this.state.storage.setAlarm(Date.now()+60000);return}
  this.connecting=(async()=>{try{this.status="connecting";const gen=++this.gen;
   const resp=await fetch("https://highrise.game/web/botapi?events=chat,tip_reaction,user_joined,user_left,user_moved,emote,reaction,message",{headers:{Upgrade:"websocket","room-id":this.roomId||this.env.HIGHRISE_ROOM_ID,"api-token":this.env.HIGHRISE_API_TOKEN,"user-agent":"highrise-room-bot/1.0 (official Highrise Bot API)"}});
   if(!resp.webSocket){this.status="connect_failed";this.lastError="HTTP "+resp.status;this.connectFails++;this.backoffUntil=Date.now()+Math.min(300000,30000*Math.pow(2,this.connectFails-1));return}
   const ws=resp.webSocket;ws.accept();this.ws=ws;
   ws.addEventListener("message",ev=>{if(gen===this.gen)this.onFrame(ev.data).catch(e=>{this.lastError=String(e).slice(0,200)})});
   const drop=()=>{if(gen===this.gen&&this.ws===ws){this.ws=null;if(this.status==="connected")this.status="disconnected";this.failPending();this.state.storage.setAlarm(Date.now()+5000)}};
   ws.addEventListener("close",drop);ws.addEventListener("error",drop);
   await this.state.storage.setAlarm(Date.now()+10000);
  }catch(e){this.status="connect_failed";this.lastError=String(e).slice(0,200);this.connectFails++;this.backoffUntil=Date.now()+Math.min(300000,30000*Math.pow(2,this.connectFails-1))}finally{this.connecting=null}})();
  return this.connecting;}
 failPending(){for(const[,r]of this.pending)r({_type:"Error",message:"disconnected"});this.pending.clear()}
 request(payload,timeout=15000){const run=async()=>{const wait=this.lastReqAt+1100-Date.now();if(wait>0)await new Promise(r=>setTimeout(r,wait));this.lastReqAt=Date.now();
  return new Promise((resolve,reject)=>{if(!this.ws)return reject(new Error("not connected"));const rid=String(++this.rid);this.pending.set(rid,resolve);try{this.ws.send(JSON.stringify({...payload,rid}))}catch(e){this.pending.delete(rid);return reject(e)}setTimeout(()=>{if(this.pending.delete(rid))reject(new Error("timeout:"+payload._type))},timeout)})};
  const p=this.reqChain.then(run,run);this.reqChain=p.catch(()=>{});return p}
 async req(payload){const r=await this.request(payload);if(r&&r._type==="Error")throw new Error(r.message||payload._type+" rejected");return r}
 async say(text,whisper=null){text=String(text).replace(/\s+/g," ").slice(0,200);const wait=this.lastChat+2000-Date.now();if(wait>0)await new Promise(r=>setTimeout(r,wait));try{await this.req({_type:"ChatRequest",message:text,whisper_target_id:whisper})}catch(e){this.debug.chatError=String(e).slice(0,120)}this.lastChat=Date.now()}
 async isStaff(user){if(!user)return false;if(user.id===this.ownerId)return true;if(STAFF_NAMES.includes((user.username||"").toLowerCase()))return true;if(this.staffCache.has(user.id))return this.staffCache.get(user.id);
  try{const r=await this.req({_type:"GetRoomPrivilegeRequest",user_id:user.id});const c=r.content||r;const ok=!!(c.designer||c.moderator);this.staffCache.set(user.id,ok);return ok}catch(e){return false}}
 parseUsers(r){let c=r&&r.content;if(c&&!Array.isArray(c))c=c.users||c.content||[];return (c||[]).map(e=>{if(Array.isArray(e))return{user:e[0],position:e[1]||null};if(e&&e.user)return{user:e.user,position:e.position||e.pos||null};return{user:e,position:e&&(e.position||null)}}).filter(x=>x.user&&x.user.id)}
 async roomUsersWithPos(){for(let i=0;i<1;i++){try{const r=await this.req({_type:"GetRoomUsersRequest"});const entries=this.parseUsers(r);this.debug.roomUsersCount=entries.length;this.debug.roomUsersFirst=entries[0]?JSON.stringify(entries[0]).slice(0,300):null;
   for(const x of entries)this.notePosition(x.user,x.position,false);
   if(entries.length)return entries;}catch(e){this.debug.roomUsersError=String(e).slice(0,160)}await new Promise(r=>setTimeout(r,700))}
  const cached=[...this.positions.values()];this.debug.roomUsersFallbackCache=cached.length;return cached}
 async roomUsers(){return (await this.roomUsersWithPos()).map(x=>x.user)}
 isAnchor(p){return !!(p&&p.entity_id!==undefined&&p.anchor_ix!==undefined)}
 isFloor(p){return !!(p&&typeof p.x==="number"&&typeof p.z==="number")}
 sameAnchor(a,b){return !!(a&&b&&String(a.entity_id)===String(b.entity_id)&&Number(a.anchor_ix)===Number(b.anchor_ix))}
 normAnchor(p){return{entity_id:String(p.entity_id),anchor_ix:Number(p.anchor_ix)}}
 async notePosition(user,position,persist=true){if(!user||!user.id||!position)return;this.positions.set(user.id,{user,position,at:Date.now()});
  if(user.id===this.myId){this.botAnchor=this.isAnchor(position)?this.normAnchor(position):null;if(this.isFloor(position))this.botPos=position;if(user.username)this.username=user.username}
  if(this.isAnchor(position)&&persist){const a=this.normAnchor(position);let anchors=await this.state.storage.get("anchors")||[];
   if(!anchors.some(x=>this.sameAnchor(x,a))){anchors.push(a);await this.state.storage.put("anchors",anchors.slice(-30))}
   const seat=await this.getSeat();
   if(!seat&&user.id!==this.myId&&(user.id===this.ownerId||STAFF_NAMES.includes((user.username||"").toLowerCase()))){await this.state.storage.put("seat",a);this.seatStatus="captured_from_owner_anchor";this.debug.seatCapturedFrom=user.username}}}
 async getSeat(){if(this.env.HIGHRISE_SEAT_ENTITY_ID)return{entity_id:String(this.env.HIGHRISE_SEAT_ENTITY_ID),anchor_ix:Number(this.env.HIGHRISE_SEAT_ANCHOR_IX||0)};return await this.state.storage.get("seat")||null}
 async walkTo(pos){if(!this.isFloor(pos))throw new Error("no floor position");const dest={x:Number(pos.x),y:Number(pos.y||0),z:Number(pos.z),facing:pos.facing||"FrontRight"};const r=await this.req({_type:"FloorHitRequest",destination:dest});this.botPos=dest;this.botAnchor=null;this.debug.lastWalk=dest;return r}
 async sitAnchor(seat){const r=await this.req({_type:"AnchorHitRequest",anchor:this.normAnchor(seat)});this.debug.lastSitRequest=this.normAnchor(seat);return r}
 async emote(id,target=null){try{const pl={_type:"EmoteRequest",emote_id:id};if(target)pl.target_user_id=target;await this.req(pl);this.debug.lastEmote=id;return true}catch(e){this.debug.emoteError=id+":"+String(e).slice(0,100);return false}}
 async loadOutfit(){try{const o=await this.req({_type:"GetUserOutfitRequest",user_id:this.myId});this.outfit=(o.content&&o.content.outfit)||o.outfit||[]}catch(e){this.outfit=[]}
  try{const inv=await this.req({_type:"GetInventoryRequest"});this.inventory=(inv.content&&inv.content.items)||inv.items||[]}catch(e){this.inventory=[]}}
 async dressTick(force=false){if(!this.myId||(this.dressed&&!force))return;if(!this.outfit||force)await this.loadOutfit();if(!this.outfit||!this.outfit.length)return;
  let outfit=this.outfit.map(i=>({type:"clothing",amount:1,id:i.id,account_bound:!!i.account_bound,active_palette:(i.active_palette===null||i.active_palette===undefined)?0:i.active_palette}));
  for(const[cat,id]of Object.entries(DRESS)){const ix=outfit.findIndex(i=>i.id.split("-")[0]===cat);const item={type:"clothing",amount:1,id,account_bound:false,active_palette:0};if(ix>=0)outfit[ix]=item;else outfit.push(item)}
  await this.req({_type:"SetOutfitRequest",outfit});
  const o=await this.req({_type:"GetUserOutfitRequest",user_id:this.myId});this.outfit=(o.content&&o.content.outfit)||o.outfit||outfit;
  const worn=this.outfit.map(i=>i.id);const missing=Object.values(DRESS).filter(id=>!worn.includes(id));
  this.dressed=!missing.length;this.outfitStatus=missing.length?("set_but_missing:"+missing.join(",")):("door_guy_flashy_suit_black_shield_glasses_black_jeans_black_boots_black_watch");}
 async seatTick(){const seat=await this.getSeat();if(!seat){this.seatStatus="no_seat_saved_sit_and_type_!seat";return false}
  if(this.sameAnchor(this.botAnchor,seat)){this.seatStatus="sitting";return true}
  const occupant=[...this.positions.values()].find(x=>x.user.id!==this.myId&&Date.now()-x.at<120000&&this.sameAnchor(x.position,seat));
  if(occupant){this.seatStatus="waiting_occupied_by_"+occupant.user.username;return false}
  try{await this.sitAnchor(seat);this.seatStatus="sit_requested";return true}catch(e){this.seatStatus="sit_failed:"+String(e).slice(0,120);this.lastError=this.seatStatus;return false}}
 spotPos(spots,name){if(spots[name]&&this.isFloor(spots[name]))return spots[name];const b=this.botPos||{x:5,y:0,z:5,facing:"FrontRight"};
  const off={door:{x:0,z:-3},bar:{x:-3,z:0},dance:{x:3,z:3}}[name]||{x:0,z:0};return{x:b.x+off.x,y:b.y||0,z:b.z+off.z,facing:"FrontRight"}}
 async goSpot(name){const spots=await this.state.storage.get("spots")||{};await this.walkTo(this.spotPos(spots,name));this.mode=name}
 async roamStep(){if(!this.roam||!this.roam.on)return;if(Date.now()<this.roam.nextAt)return;
  const steps=["door","seat","dance","anchor","bar","dance2"];const step=steps[this.roam.step%steps.length];this.roam.step++;this.roam.nextAt=Date.now()+60000;this.roam.current=step;
  try{
   if(step==="door"){await this.goSpot("door");await this.emote("emote-hello")}
   else if(step==="seat"){if(!await this.seatTick())await this.goSpot("bar")}
   else if(step==="dance"||step==="dance2"){await this.goSpot("dance");await this.emote("dance-macarena")}
   else if(step==="anchor"){const anchors=await this.state.storage.get("anchors")||[];const seat=await this.getSeat();const free=anchors.filter(a=>!this.sameAnchor(a,seat));
     if(free.length)await this.sitAnchor(free[Math.floor(Math.random()*free.length)]);else await this.goSpot("bar")}
   else if(step==="bar"){await this.goSpot("bar");await this.emote("emoji-thumbsup")}
  }catch(e){this.debug.roamError=step+":"+String(e).slice(0,140)}}
 async moveRoom(id){this.roomId=id;this.followPoll.activeSince=Date.now();this.followPoll.ownerAbsentSince=0;this.followPoll.ownerPresent=null;await this.state.storage.put("activeRoomId",id);this.returnHomeAt=0;this.backoffUntil=0;this.seatStatus="unknown";this.dressed=false;const ws=this.ws;this.ws=null;this.gen++;this.failPending();try{ws&&ws.close()}catch(e){}this.status="moving";await this.ensure()}
 parseRoomId(v){if(!v)return null;v=String(v);let m=v.match(/ownedRoomId=([a-f0-9]{24})/i)||v.match(/[?&]id=([a-f0-9]{24})/i)||v.match(/^([a-f0-9]{24})$/i);return m?m[1]:null}

 async ownerIds(){const ids=new Set(await this.state.storage.get("ownerIds")||[]);if(this.ownerId)ids.add(this.ownerId);if(this.env.HIGHRISE_OWNER_ID)ids.add(this.env.HIGHRISE_OWNER_ID);return ids}
 async learnOwner(id){if(!id)return;const ids=await this.ownerIds();if(!ids.has(id)){ids.add(id);await this.state.storage.put("ownerIds",[...ids])}}
 isOwnerUser(u,ids){return !!(u&&((ids&&ids.has(u.id))||STAFF_NAMES.includes((u.username||"").toLowerCase())))}
 async pollWebapi(rooms){const now=Date.now();if(now-this.followPoll.webapi.lastAt<300000)return;this.followPoll.webapi.lastAt=now;const out={};
  for(const id of [this.homeRoomId,...rooms.map(r=>r.id)]){try{const r=await fetch("https://webapi.highrise.game/rooms/"+id);out[id]=r.status;if(r.ok){const j=await r.json().catch(()=>null);this.debug.webapiRoomSample=JSON.stringify(j).slice(0,300)}}catch(e){out[id]="fetch_error"}}
  this.followPoll.webapi.rooms=out;this.followPoll.webapi.status=Object.values(out).every(v=>v===404)?"all_404_ownedRoomId_not_public_room_id_no_presence_data":"see_rooms"}
async sendDm(cid,text){try{await this.req({_type:"SendMessageRequest",conversation_id:cid,content:String(text).slice(0,500),type:"text"});return true}catch(e){this.dmDebug.lastError="sendDm:"+String(e).slice(0,140);return false}}
 extractRoomIdFromMessage(m,rooms){const blob=JSON.stringify(m||{});
  let mm=blob.match(/ownedRoomId=([a-f0-9]{24})/i);if(mm)return mm[1].toLowerCase();
  const skip=new Set([this.myId,this.ownerId,m&&m.sender_id,m&&m.conversation_id,m&&m.message_id,m&&m.id].filter(Boolean).map(x=>String(x).toLowerCase()));
  const hexes=[...blob.matchAll(/[a-f0-9]{24}/gi)].map(x=>x[0].toLowerCase()).filter(id=>!skip.has(id));
  const reg=new Set([this.homeRoomId,...(rooms||[]).map(r=>r.id)]);
  // invite category: content itself is usually the room id
  if(m&&m.category==="invite"){const c=String(m.content||"").trim().toLowerCase();if(/^[a-f0-9]{24}$/.test(c)&&!skip.has(c))return c;
    const inContent=hexes.find(id=>String(m.content||"").toLowerCase().includes(id));if(inContent)return inContent}
  // explicit room_id-ish fields anywhere in entities/metadata
  const walk=(o,k)=>{if(!o||typeof o!=="object")return null;for(const[key,v]of Object.entries(o)){
    if(/room/i.test(key)&&typeof v==="string"){const h=v.match(/[a-f0-9]{24}/i);if(h&&!skip.has(h[0].toLowerCase()))return h[0].toLowerCase()}
    const r=walk(v,key);if(r)return r}return null};
  const explicit=walk(m);if(explicit)return explicit;
  const registered=hexes.find(id=>reg.has(id));if(registered)return registered;
  return hexes[0]||null}
 roomByNameOrNumber(args,rooms){const a=String(args||"").trim().toLowerCase();if(!a)return null;
  const all=[{id:this.homeRoomId,name:"Dance Bar"},...(rooms||[])];
  if(/^\d+$/.test(a)){const ix=Number(a)-1;return all[ix]?all[ix].id:null}
  const norm=x=>String(x||"").toLowerCase().replace(/[^a-z0-9 ]/g," ").replace(/\s+/g," ").trim();
  const na=norm(a);if(!na)return null;
  const hit=all.find(r=>{const nr=norm(r.name);return nr&&(na.includes(nr)||nr.includes(na))});
  return hit?hit.id:null}
 async handleDmCommand(cid,m,rooms,ids){const content=String((m&&m.content)||"").trim();
  const isInvite=m&&m.category==="invite";
  const cmdMatch=content.match(/^!(\w+)\s*([\s\S]*)$/);
  if(!cmdMatch&&!isInvite)return null;
  const cmd=isInvite&&!cmdMatch?"joinroom":cmdMatch[1].toLowerCase();
  const args=cmdMatch?cmdMatch[2].trim():"";
  this.dmDebug.lastCommand="!"+cmd;
  const roomList="1=Dance Bar (home)"+(rooms.length?", "+rooms.map((r,i)=>(i+2)+"="+r.name).join(", "):"");
  if(cmd==="joinroom"||cmd==="join"||cmd==="travel"||cmd==="come"){
    const id=this.extractRoomIdFromMessage(m,rooms)||this.parseRoomId(args)||this.roomByNameOrNumber(args,rooms);
    if(!id){this.dmDebug.lastResult="joinroom_no_room_id_in_message";
      await this.sendDm(cid,"🚪 I got !joinroom but no room ID came through with that link. Send the room share link as plain text (high.rs/world?...ownedRoomId=...), or !joinroom <number>: "+roomList);
      return null}
    if(id===this.roomId){this.dmDebug.lastResult="joinroom_already_there";await this.sendDm(cid,"🚪 Already in that room.");return null}
    let rs=await this.state.storage.get("rooms")||[];
    if(id!==this.homeRoomId&&!rs.some(r=>r.id===id)){rs.push({id,name:"mod room",addedAt:Date.now()});await this.state.storage.put("rooms",rs)}
    this.dmDebug.lastResult="dm_joinroom:"+id;
    await this.sendDm(cid,"🚪 On my way — joining that room. !home brings me back to Dance Bar.");
    return id}
  if(cmd==="home"){this.dmDebug.lastResult="dm_home";await this.sendDm(cid,"🏠 Back to Dance Bar.");return this.homeRoomId}
  if(cmd==="rooms"){await this.sendDm(cid,"Rooms: "+roomList+" | Here: "+(this.roomName||this.roomId));this.dmDebug.lastResult="dm_rooms";return null}
  if(cmd==="help"){await this.sendDm(cid,"🚪 DJ da Bot DM commands: !joinroom <share link or number> !home !rooms !roam !stop !dance !door !bar");this.dmDebug.lastResult="dm_help";return null}
  if(cmd==="roam"){this.roam={on:true,step:0,nextAt:0,current:"starting"};this.mode="roam";await this.roamStep().catch(()=>{});await this.sendDm(cid,"🚶 Roaming.");this.dmDebug.lastResult="dm_roam";return null}
  if(cmd==="stop"){this.roam=null;this.mode="seat";await this.seatTick().catch(()=>{});await this.sendDm(cid,"🛑 Stopped, back to my seat.");this.dmDebug.lastResult="dm_stop";return null}
  if(cmd==="dance"){this.roam=null;this.mode="dance";try{await this.goSpot("dance")}catch(e){}await this.emote("dance-macarena");await this.sendDm(cid,"🕺 Dancing.");this.dmDebug.lastResult="dm_dance";return null}
  if(cmd==="door"||cmd==="bar"){this.roam=null;try{await this.goSpot(cmd);await this.emote(cmd==="door"?"emote-hello":"emoji-thumbsup")}catch(e){}await this.sendDm(cid,cmd==="door"?"🚪 At the door.":"🍸 At the bar.");this.dmDebug.lastResult="dm_"+cmd;return null}
  if(cmd==="follow"){this.follow=args.toLowerCase()!=="off";await this.sendDm(cid,"Follow mode "+(this.follow?"ON":"OFF"));this.dmDebug.lastResult="dm_follow";return null}
  if(cmd==="leaveroom"){let rs=await this.state.storage.get("rooms")||[];rs=rs.filter(r=>r.id!==this.roomId);await this.state.storage.put("rooms",rs);await this.sendDm(cid,"Leaving, back home.");return this.homeRoomId}
  await this.sendDm(cid,"Unknown command. Try !help");
  this.dmDebug.lastResult="dm_unknown:"+cmd;return null}
 async checkDmInvites(rooms,ids,onlyConvId=null){let convs=[];let joined=0,notJoined=0;
  if(onlyConvId){convs=[{id:onlyConvId}]}
  else{for(const nj of [true,false]){try{const r=await this.req({_type:"GetConversationsRequest",not_joined:nj});
    const c=(r&&r.conversations)||(r&&r.content&&r.content.conversations)||(Array.isArray(r&&r.content)?r.content:[]);
    if(nj)notJoined=c.length;else joined=c.length;convs.push(...c)}catch(e){this.debug.convError=String(e).slice(0,140);this.dmDebug.lastError="conversations:"+String(e).slice(0,120)}}}
  const seen=new Set(await this.state.storage.get("seenDmIds")||[]);
  let checked=0,msgs=0,target=null,handled=false;
  const seenConv=new Set();
  for(const conv of convs){const cid=conv.id||conv.conversation_id;if(!cid||seenConv.has(cid))continue;seenConv.add(cid);if(checked>=5)break;checked++;
   let list=[];try{const r=await this.req({_type:"GetMessagesRequest",conversation_id:cid});
     list=(r&&r.messages)||(r&&r.content&&r.content.messages)||(Array.isArray(r&&r.content)?r.content:[])}
   catch(e){this.dmDebug.lastError="messages:"+String(e).slice(0,120);continue}
   const members=conv.member_ids||conv.members||[];
   const fresh=[];
   for(const m of list.slice(0,10)){msgs++;const mid=m.message_id||m.id;if(mid&&seen.has(mid))continue;if(mid)seen.add(mid);fresh.push(m)}
   if(handled)continue;
   // newest first from API; act on newest authorized command/invite only, older backlog marked seen
   for(const m of fresh){const sender=m.sender_id||(m.sender&&m.sender.id);
     if(!sender||sender===this.myId)continue;
     const authorized=ids.has(sender)||(Array.isArray(members)&&members.some(id=>ids.has(id)));
     if(!authorized){this.dmDebug.lastResult="dm_unauthorized_sender";continue}
     const isCmd=/^!\w+/.test(String(m.content||"").trim())||m.category==="invite";
     if(!isCmd)continue;
     handled=true;
     target=await this.handleDmCommand(cid,m,rooms,ids).catch(e=>{this.dmDebug.lastError="dmCommand:"+String(e).slice(0,140);return null});
     break}
  }
  await this.state.storage.put("seenDmIds",[...seen].slice(-300));
  this.followPoll.conversationsChecked=checked;this.followPoll.messagesChecked=msgs;
  this.dmDebug.conversationsJoined=joined;this.dmDebug.conversationsNotJoined=notJoined;
  this.dmDebug.conversationsChecked=checked;this.dmDebug.messagesChecked=msgs;this.dmDebug.lastAt=Date.now();
  if(!handled&&this.dmDebug.lastResult==="not_run_yet")this.dmDebug.lastResult="polled_no_new_dm_command";
  return target}
 async pollFollow(force=false){const now=Date.now();if(this.polling||(!force&&now-this.followPoll.lastAt<60000))return;this.polling=true;this.followPoll.lastAt=now;
  try{this.homeRoomId=this.env.HIGHRISE_ROOM_ID;if(!this.roomId)this.roomId=await this.state.storage.get("activeRoomId")||this.homeRoomId;
   const rooms=await this.state.storage.get("rooms")||[];const ids=await this.ownerIds();
   /* webapi probe disabled: ownedRoomIds 404, no presence data, avoid needless polling */ this.followPoll.webapi.status="disabled_no_presence_data";
   // current-room owner presence (events cache + live list)
   let present=null;
   if(this.ws&&this.myId){const entries=await this.roomUsersWithPos().catch(()=>[]);present=entries.some(x=>this.isOwnerUser(x.user,ids))||[...this.positions.values()].some(x=>Date.now()-x.at<180000&&this.isOwnerUser(x.user,ids))}
   this.followPoll.ownerPresent=present;
   if(present){this.followPoll.ownerSeenAt=now;this.followPoll.ownerAbsentSince=0;this.returnHomeAt=0}
   else if(present===false&&!this.followPoll.ownerAbsentSince)this.followPoll.ownerAbsentSince=now;
   // DM invite = auto-join trigger (Markk taps invite in app, no typing)
   let target=null;
   if(this.ws&&this.myId&&this.follow)target=await this.checkDmInvites(rooms,ids).catch(e=>{this.debug.dmError=String(e).slice(0,140);return null});
   if(target&&target!==this.roomId){this.followPoll.lastInviteRoomId=target;this.followPoll.lastResult="dm_invite_auto_join:"+target;await this.moveRoom(target);return}
   // auto-return home when owner gone from a follow room
   if(this.follow&&this.roomId!==this.homeRoomId&&present===false&&this.followPoll.ownerAbsentSince&&now-this.followPoll.ownerAbsentSince>60000&&now-this.followPoll.activeSince>120000){
     this.followPoll.lastResult="owner_absent_return_home";await this.moveRoom(this.homeRoomId);return}
   this.followPoll.lastResult="polled_no_owner_room_change_active:"+(this.roomName||this.roomId)+"_ownerPresent:"+present;
  }finally{this.polling=false}}
 async tick(force=false){if(this.returnHomeAt&&Date.now()>this.returnHomeAt&&this.roomId!==this.homeRoomId){await this.moveRoom(this.homeRoomId);return}if(!this.ws||!this.myId)return;const now=Date.now();if(!force&&now-this.lastTick<15000)return;this.lastTick=now;
  await this.dressTick().catch(e=>{this.outfitStatus="dress_failed:"+String(e).slice(0,140)});
  const entries=await this.roomUsersWithPos();this.debug.entries=entries.map(x=>({u:x.user.username,pos:x.position}));
  if(this.roam&&this.roam.on)await this.roamStep();else if(this.mode==="seat"||this.mode==="door")await this.seatTick();}
 async onFrame(data){let f;try{f=JSON.parse(data)}catch(e){return}
  if(f.rid&&this.pending.has(String(f.rid))){this.pending.get(String(f.rid))(f);this.pending.delete(String(f.rid));return}
  if(f._type==="SessionMetadata"){this.myId=f.user_id;this.ownerId=f.room_info&&f.room_info.owner_id;await this.learnOwner(this.ownerId);this.followPoll.activeSince=Date.now();this.roomName=f.room_info&&f.room_info.room_name;this.debug.myIdMatchesBotId=!!(this.env.HIGHRISE_BOT_ID&&f.user_id===this.env.HIGHRISE_BOT_ID);this.status="connected";this.lastError=null;this.connectFails=0;this.dressed=false;this.lastTick=0;await this.tick(true).catch(()=>{});return}
  if(f._type==="Error"){this.lastError=f.message||"error";this.debug.lastErrorFrame={message:this.lastError,do_not_reconnect:!!f.do_not_reconnect};
   if(f.do_not_reconnect||/multilogin/i.test(this.lastError)){this.status="multilogin_backoff";this.backoffUntil=Date.now()+90000;const ws=this.ws;this.ws=null;this.gen++;this.failPending();try{ws&&ws.close()}catch(e){}await this.state.storage.setAlarm(Date.now()+90000)}return}
  if(f._type==="MessageEvent"){this.dmDebug.lastResult="message_event";try{const rooms=await this.state.storage.get("rooms")||[];const ids=await this.ownerIds();
   const target=await this.checkDmInvites(rooms,ids,f.conversation_id||null);
   if(target&&target!==this.roomId){this.followPoll.lastInviteRoomId=target;await this.moveRoom(target)}}catch(e){this.debug.dmEventError=String(e).slice(0,140);this.dmDebug.lastError=String(e).slice(0,140)}return}
  if(f._type==="UserMovedEvent"&&f.user){await this.notePosition(f.user,f.position||f.anchor);return}
  if(f._type==="UserJoinedEvent"&&f.user){await this.notePosition(f.user,f.position);if(f.user.id===this.ownerId||STAFF_NAMES.includes((f.user.username||"").toLowerCase())){this.returnHomeAt=0;this.followPoll.ownerPresent=true;this.followPoll.ownerSeenAt=Date.now();this.followPoll.ownerAbsentSince=0;await this.learnOwner(f.user.id)}if(f.user.id!==this.myId&&Date.now()-this.lastWelcomeAt>60000){this.lastWelcomeAt=Date.now();await this.say("🚪 Welcome @"+f.user.username+" — DJ da Bot at the door. !help for commands.")}return}
  if(f._type==="UserLeftEvent"&&f.user){this.positions.delete(f.user.id);if(this.follow&&(f.user.id===this.ownerId||STAFF_NAMES.includes((f.user.username||"").toLowerCase()))&&this.roomId!==this.homeRoomId){this.returnHomeAt=Date.now()+30000;this.debug.returnHomeScheduled=new Date(this.returnHomeAt).toISOString()}return}
  if(f._type==="TipReactionEvent"&&f.receiver&&f.receiver.id===this.myId&&f.sender){if(Date.now()-this.lastTipAt<30000)return;this.lastTipAt=Date.now();try{await this.req({_type:"ReactionRequest",reaction:"heart",target_user_id:f.sender.id})}catch(e){}await this.say("💖 Thank you @"+f.sender.username+"!");return}
  if(f._type==="EmoteEvent"&&f.emote_id){let seen=await this.state.storage.get("seenEmotes")||[];if(!seen.includes(f.emote_id)){seen.push(f.emote_id);await this.state.storage.put("seenEmotes",seen.slice(-100))}return}
  if(f._type!=="ChatEvent"||!f.user||f.whisper||f.user.id===this.myId)return;
  const user=f.user,text=(f.message||"").trim();if(!text.startsWith("!"))return;
  const parts=text.slice(1).trim().split(/\s+/);const cmd=(parts.shift()||"").toLowerCase();const args=parts.join(" ");const cd=this.cmdAt.get(user.id)||0;if(Date.now()-cd<5000)return;this.cmdAt.set(user.id,Date.now());
  let q=await this.state.storage.get("queue")||[];let np=await this.state.storage.get("nowPlaying")||null;
  const save=async()=>{await this.state.storage.put("queue",q);await this.state.storage.put("nowPlaying",np)};
  if(cmd==="help")await this.say("🚪 DJ da Bot (door guy, I cannot play/skip music). !queue !request <song> !rules !dance !emote <name> !emotes | Staff: !tp <user> !roam !stop !door !bar !sit !seat");
  else if(cmd==="rules")await this.say("📜 Room rules: "+RULES);
  else if(cmd==="dance"){this.roam=null;this.mode="dance";try{await this.goSpot("dance")}catch(e){}await this.emote("dance-macarena");await this.say("🕺 DJ da Bot on the dance floor!")}
  else if(cmd==="emotes"){const seen=await this.state.storage.get("seenEmotes")||[];const all=[...new Set([...Object.keys(EMOTES),...seen])];await this.say("🎭 !emote <name>: "+all.join(", ")+" — or any emote id like dance-macarena",user.id)}
  else if(cmd==="emote"){const nowE=Date.now();if(nowE-(this.lastEmoteCmd||0)<5000){await this.say("🎭 One sec — emote cooldown.",user.id);return}this.lastEmoteCmd=nowE;
   const partsE=args.split(/\s+/).filter(Boolean);const name=(partsE[0]||"").toLowerCase();const targetName=(partsE[1]||"").replace("@","");
   if(!name){await this.say("🎭 Type !emote <name> — !emotes for list",user.id);return}
   const seen=await this.state.storage.get("seenEmotes")||[];
   const id=EMOTES[name]||seen.find(x=>x.toLowerCase()===name||x.toLowerCase().endsWith("-"+name))||(/^[a-z]+-[a-z0-9-]+$/.test(name)?name:null);
   if(!id){await this.say("🎭 Don't know that emote. !emotes for list",user.id);return}
   let targetId=null;if(targetName){const users=await this.roomUsers();const t=users.find(u=>(u.username||"").toLowerCase()===targetName.toLowerCase());if(t)targetId=t.id}
   const ok=await this.emote(id,targetId||user.id).catch(()=>false);
   await this.say(ok?("🎭 "+id):("🎭 Couldn't do "+id+" — bot may not have access to it."),user.id)}
  else if(cmd==="request"){if(!args)await this.say("Type !request <song>",user.id);else if(q.length>=25)await this.say("Queue is full.");else{q.push({song:args.slice(0,80),username:user.username,user_id:user.id});await save();await this.say("🎵 Added #"+q.length+": "+args+" — @"+user.username)}}
  else if(cmd==="queue")await this.say("🎧 Now playing: "+(np||"nothing set yet")+(q.length?" | Up next: "+q.slice(0,5).map((x,i)=>(i+1)+". "+x.song).join("; "):" | Queue empty. !request <song>"));
  else if(["joinroom","leaveroom","home","rooms","follow","roam","stop","door","bar","seat","sit","seatclear","dress","nowplaying","skip","clearqueue","shoutout","mute","kick","ban","tp","teleport"].includes(cmd)){
   if(!await this.isStaff(user)){await this.say("Only room staff can use that.",user.id);return}
   if(cmd==="joinroom"){const id=this.parseRoomId(args);if(!id)await this.say("Paste the room share link after !joinroom",user.id);else{let rooms=await this.state.storage.get("rooms")||[];if(!rooms.some(r=>r.id===id)){rooms.push({id,name:"mod room",addedAt:Date.now()});await this.state.storage.put("rooms",rooms)}await this.say("🚪 Following you — moving rooms. !home brings me back to Dance Bar.");await this.moveRoom(id)}}
   else if(cmd==="leaveroom"){let rooms=await this.state.storage.get("rooms")||[];rooms=rooms.filter(r=>r.id!==this.roomId);await this.state.storage.put("rooms",rooms);await this.say("Leaving this room, back home.");await this.moveRoom(this.homeRoomId)}
   else if(cmd==="home"){await this.say("🏠 Back to Dance Bar.");await this.moveRoom(this.homeRoomId)}
   else if(cmd==="rooms"){const rooms=await this.state.storage.get("rooms")||[];await this.say("Rooms: Dance Bar (home)"+(rooms.length?", "+rooms.map(r=>r.name).join(", "):"")+" | Here: "+(this.roomName||this.roomId),user.id)}
   else if(cmd==="follow"){this.follow=args.toLowerCase()!=="off";await this.say("Follow mode "+(this.follow?"ON — I leave when you leave, home to Dance Bar.":"OFF"),user.id)}
   else if(cmd==="roam"){this.roam={on:true,step:0,nextAt:0,current:"starting"};this.mode="roam";await this.roamStep();await this.say("🚶 DJ da Bot roaming — door, seat, dance floor, bar. !stop to park me.")}
   else if(cmd==="stop"){this.roam=null;this.mode="seat";await this.seatTick();await this.say("🛑 Roam off. Back to my seat.")}
   else if(cmd==="door"||cmd==="bar"){this.roam=null;
     if(args.toLowerCase()==="set"){const cached=this.positions.get(user.id);const entries=await this.roomUsersWithPos();const me=entries.find(x=>x.user.id===user.id);const pos=(me&&me.position)||(cached&&cached.position);
       if(this.isFloor(pos)){const spots=await this.state.storage.get("spots")||{};spots[cmd]=pos;await this.state.storage.put("spots",spots);await this.say("📍 "+cmd+" spot saved.",user.id)}else await this.say("Stand at the "+cmd+" spot, move a step, then !"+cmd+" set",user.id)}
     else{try{await this.goSpot(cmd);await this.emote(cmd==="door"?"emote-hello":"emoji-thumbsup");await this.say(cmd==="door"?"🚪 DJ da Bot at the door.":"🍸 DJ da Bot at the bar.")}catch(e){await this.say("Could not walk there: "+String(e).slice(0,80),user.id)}}}
   else if(cmd==="seat"){await this.roomUsersWithPos();const cached=this.positions.get(user.id);const pos=cached&&cached.position;
     if(this.isAnchor(pos)){await this.state.storage.put("seat",this.normAnchor(pos));this.seatStatus="captured_waiting_free";await this.say("💺 Seat saved. Move off it — I got it from here.")}
     else await this.say("Sit in the seat, wiggle/move once while seated, then type !seat again.",user.id)}
   else if(cmd==="sit"){this.roam=null;this.mode="seat";await this.roomUsersWithPos();await this.seatTick();await this.say(this.seatStatus==="sitting"?"💺 Already seated.":this.seatStatus.startsWith("waiting")?"💺 Seat taken — grabbing it when free.":this.seatStatus.startsWith("no_seat")?"No seat saved yet. Sit in it + !seat.":"💺 Heading to my seat.")}
   else if(cmd==="seatclear"){await this.state.storage.delete("seat");this.seatStatus="no_seat_saved";await this.say("Seat cleared.",user.id)}
   else if(cmd==="dress"){this.dressed=false;await this.dressTick(true).catch(e=>{this.outfitStatus="dress_failed:"+String(e).slice(0,120)});await this.say("🚪 Fit check: "+this.outfitStatus,user.id)}
   else if(cmd==="nowplaying"){np=args.slice(0,80);await save();await this.say("🎧 NOW PLAYING: "+np)}
   else if(cmd==="skip"){const n=q.shift();np=n?n.song:null;await save();await this.say(n?"⏭️ Now playing: "+n.song:"⏭️ Queue empty.")}
   else if(cmd==="clearqueue"){const c=q.length;q=[];await save();await this.say("🗑️ Queue cleared ("+c+")")}
   else if(cmd==="shoutout")await this.say("📣 SHOUTOUT: "+args);
   else if(cmd==="tp"||cmd==="teleport"){const partsT=args.split(/\s+/).filter(Boolean);const name=(partsT[0]||"").replace("@","");const destName=(partsT[1]||"me").toLowerCase();
     if(!name){await this.say("Usage: !tp <user> [door|bar|dance|me]",user.id);return}
     const entries=await this.roomUsersWithPos();const t=entries.find(x=>(x.user.username||"").toLowerCase()===name.toLowerCase());
     if(!t){await this.say("Can't find @"+name+" in this room.",user.id);return}
     let dest=null;
     if(destName==="me"||destName==="here"){const me=entries.find(x=>x.user.id===user.id);dest=(me&&this.isFloor(me.position))?me.position:this.botPos}
     else if(["door","bar","dance"].includes(destName)){const spots=await this.state.storage.get("spots")||{};dest=this.spotPos(spots,destName)}
     else{const d=entries.find(x=>(x.user.username||"").toLowerCase()===destName.replace("@",""));if(d&&this.isFloor(d.position))dest=d.position}
     if(!dest||!this.isFloor(dest)){await this.say("No destination position yet — stand where you want them, move a step, retry !tp "+name+" me",user.id);return}
     try{await this.req({_type:"TeleportRequest",user_id:t.user.id,destination:{x:Number(dest.x),y:Number(dest.y||0),z:Number(dest.z),facing:dest.facing||"FrontRight"}});
       this.debug.lastTeleport={user:t.user.username,to:destName};await this.say("✨ Teleported @"+t.user.username+" → "+destName)}
     catch(e){await this.say("Teleport failed: "+String(e).slice(0,100),user.id)}}
   else{const name=(args.split(" ")[0]||"").replace("@","");const users=await this.roomUsers();const t=users.find(u=>(u.username||"").toLowerCase()===name.toLowerCase());
     if(!t||t.id===this.ownerId){await this.say("Can't moderate that user.",user.id);return}
     const payload={_type:"ModerateRoomRequest",user_id:t.id,moderation_action:cmd};if(cmd==="mute")payload.action_length=(parseInt(args.split(" ")[1])||10)*60;
     try{await this.req(payload);await this.say("Done: "+cmd+" @"+t.username)}catch(e){await this.say("Could not "+cmd+" @"+t.username)}}}
 }
}
export default{
 async fetch(req,env){const id=env.BOT.idFromName("mainv9");return env.BOT.get(id).fetch(req)},
 async scheduled(event,env,ctx){const id=env.BOT.idFromName("mainv9");ctx.waitUntil(env.BOT.get(id).fetch("https://bot/health"))}
};

