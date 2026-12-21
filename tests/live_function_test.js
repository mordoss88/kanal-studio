// Offline test of netlify/functions/live.js: fake Netlify Blobs + fake platform APIs. Run: node tests/live_function_test.js netlify/functions/live.js
const assert=require("assert");
const store={keys:{channels:{istorija:{ig:{id:"IG1",token:"t"},fb:{id:"PG1",token:"t"},yt:{refresh_token:"r"},tt:{token:"a",expires_at:Math.floor(Date.now()/1000)+86400}}},google:{client_id:"c",client_secret:"s"}}};
const calls=[];
global.fetch=async(url,opt={})=>{url=String(url);calls.push(url);const J=(o,st=200)=>({ok:st<300,status:st,json:async()=>o});
 if(url.startsWith("https://edge.test/")){const k=url.split("/").pop();if((opt.method||"GET")=="PUT"){store[k]=JSON.parse(opt.body);return J({})}return k in store?J(store[k]):J({},404)}
 const now=new Date().toISOString();
 if(url.includes("/IG1/media"))return J({data:[{id:"m1",caption:"hi",timestamp:now.replace("Z","+0000").replace(/\.\d+/,""),permalink:"p",like_count:5,comments_count:1}]});
 if(url.includes("/m1/insights"))return J({data:[{name:"views",values:[{value:100}]},{name:"shares",values:[{value:2}]}]});
 if(url.includes("graph.facebook.com/v27.0/IG1?")||url.includes("graph.facebook.com/v27.0/PG1?"))return J({followers_count:42});
 if(url.includes("/PG1/video_reels"))return J({data:[{id:"f1",description:"x",created_time:now,published:true,views:7,likes:{summary:{total_count:3}},comments:{summary:{total_count:0}},permalink_url:"/r/f1"}]});
 if(url.includes("/f1/video_insights"))return J({data:[{name:"blue_reels_play_count",values:[{value:9}]}]});
 if(url.includes("oauth2"))return J({access_token:"A"});
 if(url.includes("youtube/v3/channels"))return J({items:[{statistics:{subscriberCount:"10"},contentDetails:{relatedPlaylists:{uploads:"U"}}}]});
 if(url.includes("playlistItems"))return J({items:[{contentDetails:{videoId:"y1"}}]});
 if(url.includes("youtube/v3/videos"))return J({items:[{id:"y1",snippet:{title:"T",description:"d",publishedAt:now},status:{privacyStatus:"public"},statistics:{viewCount:"50",likeCount:"4",commentCount:"1"}}]});
 if(url.includes("video/list"))return J({data:{videos:[{id:1,video_description:"tt",create_time:1,view_count:30,like_count:2,comment_count:0,share_count:1}]},error:{code:"ok",message:""}});
 if(url.includes("user/info"))return J({data:{user:{follower_count:76}},error:{code:"ok",message:""}});
 throw new Error("unexpected "+url)};
const live=require(require("path").resolve(process.argv[2]||__dirname+"/../netlify/functions/live.js"));
const ev=(m,body)=>({httpMethod:m,body,headers:{"x-nf-site-id":"S"},blobs:Buffer.from(JSON.stringify({url:"https://edge.test",token:"k"})).toString("base64")});
(async()=>{
 let r=JSON.parse((await live.handler(ev("GET"))).body);
 assert.equal(r.state,"updated",JSON.stringify(r));
 assert.equal(r.parts["istorija|instagram"].rows[0].views,100);
 assert.equal(r.parts["istorija|facebook"].rows[0].views,9);
 assert.equal(r.parts["istorija|youtube"].rows[0].views,50);
 assert.equal(r.parts["istorija|tiktok"].rows[0].views,30);
 assert.deepEqual(r.followers.istorija,{instagram:42,facebook:42,youtube:10,tiktok:76});
 assert.equal(r.yt_units_today,3);
 const n=calls.length;
 r=JSON.parse((await live.handler(ev("GET"))).body);assert.equal(r.state,"fresh");assert.equal(calls.length,n+2);
 r=JSON.parse((await live.handler(ev("POST"))).body);assert.equal(r.state,"fresh"); // 45 s cooldown
 // expired tiktok -> error kept, other numbers stay
 store.keys.channels.istorija.tt.expires_at=1;store.snapshot.parts["istorija|tiktok"].at=0;
 r=JSON.parse((await live.handler(ev("POST",'{"next_run":"x"}'))).body);
 assert.match(r.errors["istorija|tiktok"],/expired/);assert.equal(r.parts["istorija|tiktok"].rows[0].views,30);
 // YouTube cap
 store.snapshot.yt.used=1499;store.snapshot.parts["istorija|youtube"].at=0;const c2=calls.length;
 await live.handler(ev("POST"));assert(!calls.slice(c2).some(u=>u.includes("googleapis")),"cap respected");
 // a channel that lost its keys (kombend folded into poljoprivreda, 2026-12-21) drops out of the view
 store.snapshot.parts["kombend|tiktok"]={at:Date.now(),rows:[{id:"k1",views:1}]};store.snapshot.followers.kombend={tiktok:165};
 r=JSON.parse((await live.handler(ev("GET"))).body);
 assert(!r.parts["kombend|tiktok"]&&!r.followers.kombend,"stale channel pruned");assert(r.parts["istorija|instagram"]);
 // no storage
 r=await live.handler({httpMethod:"GET",headers:{}});assert.equal(r.statusCode,503);
 console.log("live.js OK");
})().catch(e=>{console.error(e);process.exit(1)});
