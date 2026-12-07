"use client";

import { useState } from "react";
import { Bell, ChevronRight, CircleHelp, Clock3, FileAudio, LayoutDashboard, ListChecks, Search, Settings, Upload, Video, Zap } from "lucide-react";

type Meeting = { title:string; meta:string; status:string; duration:string };

const meetings: Meeting[] = [
  { title:"Q4 Product Planning", meta:"Oct 24, 2026 · 8 participants", status:"Ready", duration:"42 min" },
  { title:"Engineering Weekly Sync", meta:"Oct 23, 2026 · 6 participants", status:"Processing", duration:"28 min" },
  { title:"Customer Discovery: Acme", meta:"Oct 22, 2026 · 3 participants", status:"Ready", duration:"51 min" },
  { title:"Sprint Retrospective", meta:"Oct 21, 2026 · 7 participants", status:"Ready", duration:"35 min" },
];

export default function Page() {
  const [active,setActive] = useState("Overview");
  const nav = [
    ["Overview",LayoutDashboard],["Meetings",Video],["Actions",ListChecks],["Search",Search],["Settings",Settings]
  ] as const;

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark"><Zap size={18} fill="currentColor"/></div><span>MeetIQ</span></div>
        <div className="nav-label">Workspace</div>
        <nav>{nav.map(([label,Icon])=><button key={label} className={`nav-item ${active===label?"active":""}`} onClick={()=>setActive(label)}><Icon size={18}/><span>{label}</span></button>)}</nav>
        <div className="workspace"><div className="avatar">AC</div><div><div className="workspace-name">Acme Studio</div><div className="workspace-sub">3 members</div></div></div>
      </aside>
      <main className="main">
        <header className="topbar"><button className="icon-btn" aria-label="Help"><CircleHelp size={17}/></button><button className="icon-btn" aria-label="Notifications"><Bell size={17}/></button></header>
        <div className="content">
          <div className="page-head"><div><h1>{active==="Overview"?"Good morning, Alex":active}</h1><div className="subtitle">{active==="Overview"?"Here’s what’s happening with your meetings.":"Manage your workspace content and insights."}</div></div><div style={{display:"flex",alignItems:"center",gap:"12px"}}>{active==="Overview"?<span className="demo-tag">DEMO DATA</span>:null}{active==="Meetings"||active==="Overview"?<button className="primary"><Upload size={16}/> Upload recording</button>:null}</div></div>
          {active==="Overview" ? <Overview meetings={meetings}/> : active==="Actions" ? <Actions/> : active==="Search" ? <SearchPage/> : active==="Settings" ? <SettingsPage/> : <MeetingsPage meetings={meetings}/>}
        </div>
      </main>
    </div>
  );
}

function Overview({meetings}:{meetings:Meeting[]}) {
  return <>
    <div className="stats">
      <Stat label="Total meetings" value="24" detail="+3 this month" icon={<Video size={16}/>}/>
      <Stat label="Processing" value="2" detail="1 awaiting transcription" icon={<Clock3 size={16}/>}/>
      <Stat label="Open actions" value="18" detail="6 due this week" icon={<ListChecks size={16}/>}/>
      <Stat label="Overdue" value="3" detail="Needs your attention" icon={<Zap size={16}/>}/>
    </div>
    <div className="grid">
      <div className="card"><div className="card-head"><div className="card-title">Recent meetings</div><span className="text-link">View all</span></div>
        {meetings.map((m)=><div className="meeting-row" key={m.title}><div className="meeting-icon"><FileAudio size={17}/></div><div><div className="meeting-name">{m.title}</div><div className="meeting-meta">{m.meta}</div></div><span className={`status ${m.status.toLowerCase()}`}><i className="dot"/>{m.status}</span><div className="meeting-meta">{m.duration}</div><ChevronRight size={15} color="#a5aea9"/></div>)}
      </div>
      <div className="card"><div className="card-head"><div className="card-title">Recent activity</div></div><div className="activity">
        <Activity text="Action approved" meta="Q4 Product Planning · 12 min ago"/>
        <Activity text="Transcript ready" meta="Customer Discovery: Acme · 1 hr ago"/>
        <Activity text="Recording uploaded" meta="Engineering Weekly Sync · 2 hrs ago"/>
        <Activity text="New member joined" meta="Sam joined Acme Studio · Yesterday"/>
      </div></div>
    </div>
  </>;
}
function Stat({label,value,detail,icon}:{label:string,value:string,detail:string,icon:React.ReactNode}){return <div className="stat-card"><div className="stat-top"><span>{label}</span><div className="stat-icon">{icon}</div></div><div className="stat-value">{value}</div><div className="stat-detail">{detail}</div></div>}
function Activity({text,meta}:{text:string,meta:string}){return <div className="activity-row"><div className="activity-dot"/><div><div className="activity-text">{text}</div><div className="activity-meta">{meta}</div></div></div>}
function MeetingsPage({meetings}:{meetings:Meeting[]}){return <><div className="toolbar"><div className="searchbox"><Search size={16}/><input placeholder="Search meetings"/></div><button className="secondary">All statuses</button></div><div className="card">{meetings.map((m:Meeting)=><div className="meeting-row" key={m.title}><div className="meeting-icon"><FileAudio size={17}/></div><div><div className="meeting-name">{m.title}</div><div className="meeting-meta">{m.meta}</div></div><span className={`status ${m.status.toLowerCase()}`}><i className="dot"/>{m.status}</span><div className="meeting-meta">{m.duration}</div><ChevronRight size={15}/></div>)}</div></>}
function Actions(){const rows=[["Finalize pricing section","Q4 Product Planning","Priya Shah","Dec 2","High","Open"],["Share customer interview notes","Customer Discovery","Alex Chen","Nov 28","Medium","Open"],["Update API migration plan","Engineering Sync","Jordan Lee","Nov 30","Medium","In progress"],["Send retrospective summary","Sprint Retrospective","Morgan Davis","Nov 25","Low","Done"]];return <><div className="toolbar"><div className="searchbox"><Search size={16}/><input placeholder="Search actions"/></div><button className="secondary">All owners</button><button className="secondary">All statuses</button></div><div className="card" style={{overflowX:"auto"}}><table className="table"><thead><tr><th>Action</th><th>Meeting</th><th>Owner</th><th>Due date</th><th>Priority</th><th>Status</th></tr></thead><tbody>{rows.map(r=><tr key={r[0]}>{r.map((c,i)=>i===4||i===5?<td key={c}><span className={`badge ${c.toLowerCase().replace(" ",".")}`}>{c}</span></td>:<td key={c}>{c}</td>)}</tr>)}</tbody></table></div></>}
function SearchPage(){return <><div className="toolbar"><div className="searchbox" style={{height:"48px"}}><Search size={18}/><input placeholder="Search across meetings and transcripts"/></div><button className="primary">Search</button></div><div className="card"><div className="card-head"><div className="card-title">Recent searches</div></div>{["API migration timeline","pricing objections","test report","retrospective action items"].map((q,i)=><div className="meeting-row" key={q} style={{gridTemplateColumns:"38px 1fr 26px"}}><div className="meeting-icon"><Search size={16}/></div><div><div className="meeting-name">{q}</div><div className="meeting-meta">Searched {i+1} day{i?"s":""} ago</div></div><ChevronRight size={15}/></div>)}</div></>}
function SettingsPage(){return <div className="card" style={{maxWidth:"720px"}}><div className="card-head"><div className="card-title">Workspace settings</div></div><div style={{padding:"20px",display:"grid",gap:"18px"}}><label style={{display:"grid",gap:"7px",fontSize:"12px",fontWeight:700}}>Workspace name<input defaultValue="Acme Studio" style={{height:"42px",border:"1px solid var(--line)",borderRadius:"8px",padding:"0 12px"}}/></label><label style={{display:"grid",gap:"7px",fontSize:"12px",fontWeight:700}}>Retention policy<select defaultValue="until deleted" style={{height:"42px",border:"1px solid var(--line)",borderRadius:"8px",padding:"0 12px",background:"white"}}><option>Retain until deleted</option><option>Delete after 90 days</option></select></label><button className="primary" style={{width:"max-content"}}>Save changes</button></div></div>}
