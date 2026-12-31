// Omni Studio's own effects, drawn on the graphics card. One effect per block:
//   //# name | Label | Shelf | param=default:low:high ... colour params start with # | passes=N | ae=match name of the After Effects equivalent
// then `vec4 fx(vec2 uv)` returning premultiplied colour. Available: tex (previous pass), src (the untouched layer),
// res (pixels), time (seconds), pass (0,1,2), hash(), noise(), luma(), TAU.

//# glow | Glow | Light | amount=1.2:0:4 radius=40:0:200 threshold=0.35:0:1 | passes=3 | ae=ADBE Glo2
vec4 fx(vec2 uv){
  if(pass==2) { vec4 b=texture2D(src,uv), g=texture2D(tex,uv)*amount; return vec4(b.rgb+g.rgb, clamp(b.a+g.a*0.6,0.,1.)); }
  vec2 d=(pass==0?vec2(1.,0.):vec2(0.,1.))*radius/res/12.; vec4 s=vec4(0.); float w=0.;
  for(int i=-12;i<=12;i++){ float k=exp(-float(i*i)/50.); vec4 c=texture2D(tex,uv+d*float(i)); if(pass==0) c*=smoothstep(threshold,threshold+.25,luma(c.rgb)); s+=c*k; w+=k; }
  return s/w; }

//# softglow | Soft glow | Light | amount=0.6:0:2 radius=80:0:300 | passes=3
vec4 fx(vec2 uv){
  if(pass==2){ vec4 b=texture2D(src,uv), g=texture2D(tex,uv)*amount; return vec4(1.-(1.-b.rgb)*(1.-clamp(g.rgb,0.,1.)), clamp(b.a+g.a*.5,0.,1.)); }
  vec2 d=(pass==0?vec2(1.,0.):vec2(0.,1.))*radius/res/14.; vec4 s=vec4(0.); float w=0.;
  for(int i=-14;i<=14;i++){ float k=exp(-float(i*i)/70.); s+=texture2D(tex,uv+d*float(i))*k; w+=k; } return s/w; }

//# neon | Neon edge | Light | amount=2:0:5 width=3:1:12 #color=#5eead4 | ae=ADBE Find Edges
vec4 fx(vec2 uv){ vec2 d=width/res; float a=texture2D(tex,uv).a, e=0.;
  for(int i=0;i<12;i++){ float t=float(i)*TAU/12.; e+=abs(texture2D(tex,uv+vec2(cos(t),sin(t))*d).a-a); e+=.35*texture2D(tex,uv+vec2(cos(t),sin(t))*d*5.).a*(1.-a); }
  e=clamp(e/6.*amount,0.,1.5); vec4 b=texture2D(tex,uv); return vec4(b.rgb+color*e, clamp(b.a+e,0.,1.)); }

//# lightsweep | Light sweep | Light | amount=0.9:0:3 width=0.12:0.01:0.5 angle=25:-90:90 speed=0.5:0:3 | ae=CC Light Sweep
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); float r=radians(angle); vec2 p=(uv-.5)*vec2(res.x/res.y,1.); float x=p.x*cos(r)+p.y*sin(r);
  float at=fract(time*speed)*3.-1.5; float s=exp(-pow((x-at)/width,2.)*4.); s*=smoothstep(.02,.25,luma(b.rgb)); return vec4(b.rgb+b.a*s*amount,b.a); }  // black stays black: no lit box around a picture

//# rays | Light rays | Light | amount=0.8:0:3 reach=0.35:0:1 x=0.5:0:1 y=0.5:0:1 | ae=CC Light Rays
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv),s=vec4(0.); vec2 d=(uv-vec2(x,1.-y))*reach/28.; vec2 p=uv; float k=1.;
  for(int i=0;i<28;i++){ p-=d; vec4 c=texture2D(tex,p); s+=c*k*smoothstep(.3,.9,luma(c.rgb)); k*=.93; } s*=amount/14.; return vec4(b.rgb+s.rgb,clamp(b.a+s.a*.5,0.,1.)); }

//# dropshadow | Drop shadow | Light | opacity=0.6:0:1 offset=14:0:200 softness=24:0:120 angle=135:0:360 #color=#000000 | passes=1 | ae=ADBE Drop Shadow
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); float r=radians(angle); vec2 o=vec2(-sin(r),-cos(r))*offset/res; float s=0.,w=0.;
  for(int i=-4;i<=4;i++) for(int j=-4;j<=4;j++){ vec2 q=vec2(float(i),float(j)); float k=exp(-dot(q,q)/9.); s+=texture2D(tex,uv+o+q*softness/4./res).a*k; w+=k; }
  float a=s/w*opacity*(1.-b.a); return vec4(b.rgb+color*a,b.a+a); }

//# innershadow | Inner shade | Light | opacity=0.7:0:1 offset=8:0:80 softness=16:1:80 #color=#000000
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); float s=0.,w=0.; for(int i=-3;i<=3;i++) for(int j=-3;j<=3;j++){ vec2 q=vec2(float(i),float(j)); s+=1.-texture2D(tex,uv+(vec2(-offset,offset)+q*softness/3.)/res).a; w+=1.; }
  float a=s/w*opacity; return vec4(mix(b.rgb,color*b.a,a),b.a); }

//# bevel | Bevel and shine | Light | depth=1.4:0:5 size=5:1:30 angle=130:0:360 | ae=ADBE Bevel Alpha
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); vec2 d=size/res; vec2 g=vec2(texture2D(tex,uv+vec2(d.x,0.)).a-texture2D(tex,uv-vec2(d.x,0.)).a, texture2D(tex,uv+vec2(0.,d.y)).a-texture2D(tex,uv-vec2(0.,d.y)).a);
  float r=radians(angle); float l=dot(-g,vec2(cos(r),sin(r)))*depth; return vec4(clamp(b.rgb+l*b.a,0.,1.),b.a); }

//# blur | Gaussian blur | Blur | radius=20:0:200 | passes=2 | ae=ADBE Gaussian Blur 2
vec4 fx(vec2 uv){ vec2 d=(pass==0?vec2(1.,0.):vec2(0.,1.))*radius/res/12.; vec4 s=vec4(0.); float w=0.; for(int i=-12;i<=12;i++){ float k=exp(-float(i*i)/50.); s+=texture2D(tex,uv+d*float(i))*k; w+=k; } return s/w; }

//# dirblur | Directional blur | Blur | reach=40:0:300 angle=0:0:180 | ae=ADBE Motion Blur
vec4 fx(vec2 uv){ float r=radians(angle); vec2 d=vec2(cos(r),sin(r))*reach/res/24.; vec4 s=vec4(0.); for(int i=-12;i<=12;i++) s+=texture2D(tex,uv+d*float(i)); return s/25.; }

//# zoomblur | Zoom blur | Blur | amount=0.2:0:1 x=0.5:0:1 y=0.5:0:1 | ae=ADBE Radial Blur
vec4 fx(vec2 uv){ vec2 c=vec2(x,1.-y); vec4 s=vec4(0.); for(int i=0;i<24;i++) s+=texture2D(tex,c+(uv-c)*(1.-amount*float(i)/24.)); return s/24.; }

//# sharpen | Sharpen | Blur | amount=0.8:0:4 | ae=ADBE Sharpen
vec4 fx(vec2 uv){ vec2 d=1./res; vec4 b=texture2D(tex,uv); vec4 n=texture2D(tex,uv+vec2(d.x,0.))+texture2D(tex,uv-vec2(d.x,0.))+texture2D(tex,uv+vec2(0.,d.y))+texture2D(tex,uv-vec2(0.,d.y)); return vec4(clamp(b.rgb+(b.rgb*4.-n.rgb)*amount,0.,b.a),b.a); }

//# color | Colour correct | Colour | brightness=0:-1:1 contrast=1:0:3 saturation=1:0:3 hue=0:-180:180 | ae=ADBE HUE SATURATION
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); vec3 c=b.a>0.?b.rgb/b.a:b.rgb; float h=radians(hue); vec3 k=vec3(.57735); c=c*cos(h)+cross(k,c)*sin(h)+k*dot(k,c)*(1.-cos(h));
  c=(c-.5)*contrast+.5+brightness; c=mix(vec3(luma(c)),c,saturation); return vec4(clamp(c,0.,1.)*b.a,b.a); }

//# exposure | Exposure | Colour | stops=0.5:-4:4 gamma=1:0.2:3 | ae=ADBE Exposure2
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); vec3 c=pow(max(b.rgb/max(b.a,.001)*pow(2.,stops),0.),vec3(1./gamma)); return vec4(clamp(c,0.,1.)*b.a,b.a); }

//# tint | Two-tone | Colour | amount=1:0:1 #dark=#1b1140 #light=#ffd9a0 | ae=ADBE Tint
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); vec3 c=mix(dark,light,luma(b.rgb/max(b.a,.001))); return vec4(mix(b.rgb,c*b.a,amount),b.a); }

//# cinematic | Teal and orange | Colour | amount=0.7:0:1
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); vec3 c=b.rgb/max(b.a,.001); float l=luma(c); vec3 g=c+mix(vec3(-.06,.03,.1),vec3(.12,.03,-.09),smoothstep(.2,.8,l)); g=(g-.5)*1.12+.5; return vec4(mix(c,clamp(g,0.,1.),amount)*b.a,b.a); }

//# gradient | Gradient ramp | Colour | amount=1:0:1 angle=90:0:360 #from=#7a5cff #to=#ff5c8a | ae=ADBE Ramp
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); float r=radians(angle); float t=clamp(dot(uv-.5,vec2(cos(r),sin(r)))+.5,0.,1.); return vec4(mix(b.rgb,mix(to,from,t)*b.a,amount),b.a); }

//# invert | Invert | Colour | amount=1:0:1 | ae=ADBE Invert
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); return vec4(mix(b.rgb,b.a-b.rgb,amount),b.a); }

//# posterize | Posterize | Colour | levels=5:2:24 | ae=ADBE Posterize
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); vec3 c=floor(b.rgb/max(b.a,.001)*levels+.5)/levels; return vec4(c*b.a,b.a); }

//# chromakey | Green screen | Colour | tolerance=0.32:0:1 softness=0.12:0.01:0.6 #key=#00ff00 | ae=ADBE Color Key
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); vec3 c=b.rgb/max(b.a,.001); vec2 p=vec2(c.r-luma(c),c.b-luma(c)),q=vec2(key.r-luma(key),key.b-luma(key)); float a=smoothstep(tolerance,tolerance+softness,distance(p,q)*1.6); c.g=min(c.g,max(c.r,c.b)+.1*a); return vec4(c,1.)*b.a*a; }

//# wave | Wave warp | Distort | height=18:0:200 reach=160:10:800 speed=1:0:6 angle=0:0:180 | ae=ADBE Wave Warp
vec4 fx(vec2 uv){ float r=radians(angle); vec2 a=vec2(cos(r),sin(r)); vec2 p=uv*res; float w=sin(dot(p,a)/reach*TAU+time*speed*TAU)*height; return texture2D(tex,uv+vec2(-a.y,a.x)*w/res); }

//# turbulent | Turbulent displace | Distort | amount=40:0:300 size=140:10:800 speed=0.4:0:4 | ae=ADBE Turbulent Displace
vec4 fx(vec2 uv){ vec2 p=uv*res/size; vec2 d=vec2(noise(p+time*speed)+.5*noise(p*2.1-time*speed),noise(p+37.+time*speed)+.5*noise(p*2.1+11.))-.75; return texture2D(tex,uv+d*amount/res); }

//# ripple | Ripple | Distort | amount=14:0:100 size=60:8:400 speed=1:0:5 x=0.5:0:1 y=0.5:0:1 | ae=CC Ripple Pulse
vec4 fx(vec2 uv){ vec2 p=(uv-vec2(x,1.-y))*res; float l=length(p)+.001; return texture2D(tex,uv+p/l*sin(l/size*TAU-time*speed*TAU)*amount/res); }

//# bulge | Bulge | Distort | amount=0.4:-1:1 radius=0.4:0.05:1 x=0.5:0:1 y=0.5:0:1 | ae=ADBE Bulge
vec4 fx(vec2 uv){ vec2 c=vec2(x,1.-y),p=uv-c; vec2 q=p*vec2(res.x/res.y,1.); float l=length(q)/radius; if(l<1.) p*=mix(1.,pow(l,.9)*.5+.5*l*l,amount*(1.-l*l)); return texture2D(tex,c+p); }

//# twirl | Twirl | Distort | angle=120:-720:720 radius=0.5:0.05:1.5 | ae=ADBE Twirl
vec4 fx(vec2 uv){ vec2 p=(uv-.5)*vec2(res.x/res.y,1.); float k=max(0.,1.-length(p)/radius), a=radians(angle)*k*k; p=mat2(cos(a),-sin(a),sin(a),cos(a))*p; return texture2D(tex,p/vec2(res.x/res.y,1.)+.5); }

//# kaleido | Kaleidoscope | Distort | sides=6:2:24 spin=0.05:-1:1 | ae=CC Kaleida
vec4 fx(vec2 uv){ vec2 p=(uv-.5)*vec2(res.x/res.y,1.); float a=atan(p.y,p.x)+time*spin*TAU, s=TAU/floor(sides); a=abs(mod(a,s)-s*.5); p=length(p)*vec2(cos(a),sin(a)); return texture2D(tex,abs(fract(p/vec2(res.x/res.y,1.)*.5+.25)*2.-1.)); }

//# mirror | Mirror | Distort | center=0.5:0:1 vertical=0:0:1 | ae=ADBE Mirror
vec4 fx(vec2 uv){ if(vertical>.5) uv.y=center+abs(uv.y-center); else uv.x=center-abs(uv.x-center); return texture2D(tex,uv); }

//# glitch | Digital glitch | Stylize | amount=0.6:0:2 speed=8:0:30 bands=18:2:80
vec4 fx(vec2 uv){ float t=floor(time*speed); float on=step(.45,hash(vec2(t,3.))); float b=floor(uv.y*bands); float s=(hash(vec2(b,t))-.5)*step(.6,hash(vec2(b,t+9.)))*.12*amount*on; float c=.006*amount*(on+.2);
  vec4 r=texture2D(tex,uv+vec2(s+c,0.)),g=texture2D(tex,uv+vec2(s,0.)),l=texture2D(tex,uv+vec2(s-c,0.)); return vec4(r.r,g.g,l.b,max(max(r.a,g.a),l.a)); }

//# rgbsplit | RGB split | Stylize | amount=8:0:80 angle=0:0:360
vec4 fx(vec2 uv){ float r=radians(angle); vec2 d=vec2(cos(r),sin(r))*amount/res; vec4 a=texture2D(tex,uv+d),g=texture2D(tex,uv),b=texture2D(tex,uv-d); return vec4(a.r,g.g,b.b,max(max(a.a,g.a),b.a)); }

//# mosaic | Mosaic | Stylize | size=16:2:200 | ae=ADBE Mosaic
vec4 fx(vec2 uv){ vec2 s=size/res; return texture2D(tex,(floor(uv/s)+.5)*s); }

//# halftone | Halftone dots | Stylize | size=10:3:60 angle=30:0:90
vec4 fx(vec2 uv){ float r=radians(angle); mat2 m=mat2(cos(r),-sin(r),sin(r),cos(r)); vec4 b=texture2D(tex,uv); vec2 p=fract(m*(uv*res)/size)-.5; float d=smoothstep(.06,-.06,length(p)-sqrt(luma(b.rgb/max(b.a,.001)))*.62); return b*d; }

//# scanlines | Old screen | Stylize | amount=0.35:0:1 lines=300:40:1200 curve=0.08:0:0.4
vec4 fx(vec2 uv){ vec2 p=uv-.5; p*=1.+dot(p,p)*curve; uv=p+.5; vec4 b=texture2D(tex,uv); float s=.5+.5*sin(uv.y*lines*TAU); return vec4(b.rgb*(1.-amount*s)*(1.-.04*sin(time*40.)*amount),b.a)*step(abs(p.x),.5)*step(abs(p.y),.5); }

//# grain | Film grain | Stylize | amount=0.12:0:1 | ae=ADBE Noise2
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); return vec4(clamp(b.rgb+(hash(uv*res+fract(time)*991.)-.5)*amount*b.a,0.,1.),b.a); }

//# vignette | Vignette | Stylize | amount=0.6:0:1 size=0.75:0.1:1.5 | ae=CS Vignette
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); return vec4(b.rgb*(1.-amount*smoothstep(size*.5,size,length(uv-.5))),b.a); }

//# outline | Outline | Stylize | width=6:0:40 #color=#ffffff | ae=ADBE Stroke
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); float a=0.; for(int i=0;i<24;i++){ float t=float(i)*TAU/24.; vec2 o=vec2(cos(t),sin(t))*width/res; a=max(a,max(texture2D(tex,uv+o).a,texture2D(tex,uv+o*.5).a)); } a*=1.-b.a; return vec4(b.rgb+color*a,b.a+a); }

//# clouds | Fractal clouds | Generate | amount=1:0:1 size=220:20:1200 speed=0.3:0:3 #dark=#0b1030 #light=#8fb4ff | ae=ADBE Fractal Noise
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); vec2 p=uv*res/size; float n=0.,k=.5; for(int i=0;i<5;i++){ n+=k*noise(p+time*speed*.3); p=p*2.03+17.; k*=.5; } return vec4(mix(b.rgb,mix(dark,light,smoothstep(.2,.8,n))*b.a,amount),b.a); }

//# particles | Floating particles | Generate | amount=1:0:2 size=5:1:40 speed=0.15:0:2 #color=#ffe6b0 | ae=CC Particle World
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); float s=0.; for(int i=0;i<40;i++){ float f=float(i); vec2 p=vec2(hash(vec2(f,1.)),fract(hash(vec2(f,2.))+time*speed*(.4+hash(vec2(f,3.))))); p.x+=.03*sin(time+f); float z=size*(.4+hash(vec2(f,4.))); s+=exp(-pow(length((uv-p)*res)/z,2.))*(.4+.6*hash(vec2(f,5.))); } s=clamp(s*amount,0.,1.); return vec4(b.rgb+color*s,clamp(b.a+s,0.,1.)); }

//# grid | Grid lines | Generate | size=80:8:400 width=2:1:20 opacity=0.5:0:1 #color=#6ea8ff | ae=ADBE Grid
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); vec2 p=mod(uv*res,size); float g=max(step(p.x,width),step(p.y,width))*opacity; return vec4(mix(b.rgb,color,g),max(b.a,g)); }

//# wipe | Linear wipe | Transition | done=0.5:0:1 angle=0:0:360 feather=0.05:0.001:0.5 | ae=ADBE Linear Wipe
vec4 fx(vec2 uv){ float r=radians(angle); float x=dot(uv-.5,vec2(cos(r),sin(r)))/(abs(cos(r))+abs(sin(r)))+.5; return texture2D(tex,uv)*smoothstep(done*(1.+feather)-feather,done*(1.+feather)+.0001,x); }

//# iris | Iris wipe | Transition | done=0.5:0:1 feather=0.04:0.001:0.5
vec4 fx(vec2 uv){ float d=length((uv-.5)*vec2(res.x/res.y,1.))/length(vec2(res.x/res.y,1.)*.5); return texture2D(tex,uv)*(1.-smoothstep((1.-done)*(1.+feather)-feather,(1.-done)*(1.+feather)+.0001,d)); }

//# blinds | Venetian blinds | Transition | done=0.5:0:1 count=12:2:60 angle=0:0:180 | ae=ADBE Venetian Blinds
vec4 fx(vec2 uv){ float r=radians(angle); return texture2D(tex,uv)*step(done,fract(dot(uv,vec2(cos(r),sin(r)))*count)+.0001); }

//# dissolve | Burn dissolve | Transition | done=0.5:0:1 size=90:10:600 #edge=#ff8a3c
vec4 fx(vec2 uv){ vec4 b=texture2D(tex,uv); float n=(noise(uv*res/size)+.5*noise(uv*res/size*2.3))/1.5; float k=done*1.15-.07; float a=smoothstep(k,k+.02,n), e=(1.-smoothstep(k+.02,k+.09,n))*a*step(.001,done); return vec4(b.rgb*a+edge*e*b.a,b.a*a); }

//# pixels | Pixel build | Transition | done=0.5:0:1 size=34:6:200 angle=0:0:360 order=0.6:0:1 #edge=#7ac2c9
vec4 fx(vec2 uv){ float r=radians(angle); vec2 q=uv*res/size, i=floor(q), c=(i+.5)*size/res; float x=dot(c-.5,vec2(cos(r),sin(r)))/(abs(cos(r))+abs(sin(r)))+.5;
  float k=clamp(((1.-done)*1.3-mix(hash(i),x,order))/.28,0.,1.); vec2 f=abs(fract(q)-.5); if(k<=0.||max(f.x,f.y)>k*.5+.001) return vec4(0.);
  vec4 b=mix(texture2D(tex,c),texture2D(tex,uv),smoothstep(.55,1.,k)); return vec4(b.rgb+edge*b.a*(1.-k)*1.2,b.a); }

//# scan | Scan build | Transition | done=0.5:0:1 angle=270:0:360 size=26:4:120 band=0.16:0.02:0.5 #edge=#5fe0e6
vec4 fx(vec2 uv){ float r=radians(angle), n=abs(cos(r))+abs(sin(r)), d=(1.-done)*(1.+band)-dot(uv-.5,vec2(cos(r),sin(r)))/n-.5; if(d<=0.) return vec4(0.); if(d>=band) return texture2D(tex,uv);
  float k=d/band, z=max(1.,size*(1.-k)); vec4 b=mix(texture2D(tex,(floor(uv*res/z)+.5)*z/res),texture2D(tex,uv),k); return vec4(b.rgb+edge*b.a*(exp(-d*90.)*2.+(1.-k)*.35),b.a); }

//# slices | Data slices | Transition | done=0.5:0:1 count=40:4:200 push=0.3:0:1
vec4 fx(vec2 uv){ float i=floor(uv.y*count), k=clamp(((1.-done)*1.4-hash(vec2(i,7.))*.4),0.,1.); k=1.-pow(1.-k,3.); float s=(hash(vec2(i,3.))<.5?-1.:1.)*(1.-k)*push;
  vec2 p=uv+vec2(s,0.); if(p.x<0.||p.x>1.) return vec4(0.); vec4 b=texture2D(tex,p); float o=s*.12; b.r=mix(b.r,texture2D(tex,p+vec2(o,0.)).r,1.-k); b.b=mix(b.b,texture2D(tex,p-vec2(o,0.)).b,1.-k); return b*smoothstep(0.,.35,k); }

//# dots | Dot build | Transition | done=0.5:0:1 size=30:6:120 angle=45:0:360
vec4 fx(vec2 uv){ float r=radians(angle); vec2 q=uv*res/size, c=(floor(q)+.5)*size/res; float x=dot(c-.5,vec2(cos(r),sin(r)))/(abs(cos(r))+abs(sin(r)))+.5; float k=clamp(((1.-done)*1.5-x)/.5,0.,1.);
  return texture2D(tex,uv)*(1.-smoothstep(k*.78-.05,k*.78+.0001,length(fract(q)-.5)))*step(.0001,k); }
