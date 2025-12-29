import streamlit as st
import requests
import json
import time
import os
import zipfile
import io
import base64
import uuid
from PIL import Image

# ==========================================
# 0. 基础配置 & 依赖加载
# ==========================================
st.set_page_config(page_title="✨ AI 绘图工坊 (Pro)", page_icon="🎨", layout="wide")

# 抠图库检查
HAS_REMBG = False 
try:
    from rembg import remove
    HAS_REMBG = True
except ImportError:
    pass

# 全局状态初始化
if 'generated_history' not in st.session_state: st.session_state.generated_history = {} 
# 替换原来的单文本状态，改为列表状态，支持多画面
if 'prompt_list' not in st.session_state: 
    st.session_state.prompt_list = [{"id": str(uuid.uuid4()), "text": ""}]

# ==========================================
# 1. 核心功能函数 (火山引擎)
# ==========================================

def call_doubao_chat_refine(user_text, api_key):
    """Chat模型润色"""
    if not user_text.strip(): return ""
    url = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    
    system_prompt = """
    你是一名AI绘画提示词专家。将用户的描述改写为适合生图的提示词。
    要求：结构清晰（主体+动作+环境+氛围），去除废话，画面感强。
    仅输出改写后的内容。
    """
    
    payload = {
        "model": "doubao-seed-1-6-250615", 
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text}
        ]
    }
    no_proxy = {"http": None, "https": None}
    try:
        resp = requests.post(url, json=payload, headers=headers, proxies=no_proxy, timeout=60)
        if resp.status_code == 200:
            return resp.json()['choices'][0]['message']['content']
        return f"Error: {resp.text}"
    except Exception as e:
        return f"请求失败: {e}"

def generate_image_doubao(prompt, size_str, api_key, ref_image_base64=None):
    """生图模型"""
    url = "https://ark.cn-beijing.volces.com/api/v3/images/generations"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    
    payload = {
        "model": "doubao-seedream-4-0-250828", 
        "prompt": prompt,
        "response_format": "url",
        "size": size_str,
        "watermark": False
    }
    if ref_image_base64: payload["image"] = ref_image_base64

    no_proxy = {"http": None, "https": None}
    urls = []
    
    # 串行生成4张 (保证质量)
    for _ in range(4):
        try:
            resp = requests.post(url, json=payload, headers=headers, timeout=120, proxies=no_proxy)
            res = resp.json()
            if "data" in res: urls.append(res["data"][0]["url"])
        except: pass
            
    return urls

def process_uploaded_image(uploaded_file):
    if uploaded_file:
        try:
            b64 = base64.b64encode(uploaded_file.getvalue()).decode('utf-8')
            return f"data:{uploaded_file.type};base64,{b64}"
        except: return None
    return None

# ==========================================
# 2. 界面逻辑
# ==========================================

with st.sidebar:
    st.title("⚙️ 配置")
    st.info("🚀 国内直连 | 豆包模型驱动")
try:
    # 优先读取 Streamlit Secrets
    default_key = st.secrets["VOLC_API_KEY"]
except:
    default_key = ""

# 如果读取到了，就隐藏输入框，或者自动填入
if default_key:
    # 方案 A：直接隐藏输入框，默默使用（对朋友最傻瓜）
    volc_api_key = default_key
    st.sidebar.success("✅ 已自动加载内置 Key")
else:
    # 方案 B：没配置才显示输入框
    volc_api_key = st.sidebar.text_input("火山引擎 API Key", type="password")
    st.divider()
    if st.button("🗑️ 清空所有历史记录"):
        st.session_state.generated_history = {}
        st.session_state.prompt_list = [{"id": str(uuid.uuid4()), "text": ""}]
        st.rerun()

st.title("🎨 AI 绘图工坊 (Pro)")

# --- Step 1: 画风与尺寸 ---
with st.container(border=True):
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("1️⃣ 设定画风")
        
        # === 核心升级：20种精选画风库 ===
        # 格式：显示名称 (用于下拉框)
        # 注意：这里的名称会直接拼接到 Prompt 中，所以括号里的描述也很重要
        style_options = [
            "自定义",
            
            # --- 热门/潮流 ---
            "迪士尼/皮克斯动画 (Disney/Pixar)",
            "3D 盲盒公仔 (Pop Mart风)",
            "宫崎骏动漫 (Ghibli Studio)",
            "赛博朋克 (Cyberpunk)",
            
            # --- 东方美学 ---
            "中国水墨山水 (Ink Wash Painting)",
            "敦煌壁画 (Dunhuang Art)",
            "古风工笔画 (Gongbi)",
            "中国风绘本 (Chinese Illustration)",
            
            # --- 西方艺术 ---
            "印象派油画 (莫奈/梵高风格)",
            "水彩童话插画 (Watercolor)",
            "古典厚涂油画 (Classic Oil)",
            "复古美漫 (Vintage Comic)",
            
            # --- 设计与数字 ---
            "极简扁平矢量图 (Flat Vector)",
            "8-bit 像素艺术 (Pixel Art)",
            "剪纸艺术 (Paper Cut)",
            "Low Poly (低多边形风格)",
            
            # --- 摄影与写实 ---
            "虚幻引擎5真实感 (UE5 Render)",
            "国家地理摄影 (National Geographic)",
            "柯达胶片颗粒感 (Kodak Film)",
            "建筑设计手绘草图 (Sketch)"
        ]
        
        base_style = st.selectbox("选择画风", style_options, index=1) # 默认选第2个(3D盲盒)
        
        final_style = base_style
        # 自定义模式下，允许用户自己写
        if base_style == "自定义":
            final_style = st.text_input("请输入画风描述", placeholder="例如：由韦斯·安德森执导的电影画面，对称构图，糖果色...")

    with col2:
        st.subheader("2️⃣ 设定尺寸")
        # 调整顺序，将 16:9 放在第一位作为默认
        size_map = {
            # --- 常用基础 ---
            "16:9 (电脑壁纸/视频 - 1920x1080)": "1920x1080",
            "9:16 (手机壁纸/抖音 - 1080x1920)": "1080x1920",
            "1:1 (方形/头像 - 1280x1280)": "1280x1280",
            
            # --- 社交媒体 ---
            "3:4 (小红书/海报 - 1152x1536)": "1152x1536",
            "4:3 (公众号/PPT - 1536x1152)": "1536x1152",
            "4:5 (Instagram/电商 - 1024x1280)": "1024x1280",
            
            # --- 摄影与电影 ---
            "21:9 (电影超宽屏 - 1920x832)": "1920x832",
            "3:2 (经典摄影横构图 - 1536x1024)": "1536x1024",
            "2:3 (经典摄影竖构图 - 1024x1536)": "1024x1536",
            
            # --- 特殊 ---
            "32:9 (双屏超长全景 - 2048x576)": "2048x576" 
        }
        selected_size_label = st.selectbox("选择比例", list(size_map.keys()), index=0)
        final_size_str = size_map[selected_size_label]

# --- Step 2: 批量描述画面 ---
st.write("")
st.subheader("3️⃣ 描述画面 (支持多场景)")

# 动态输入框容器
with st.container(border=True):
    # 遍历 session_state 中的列表
    for i, item in enumerate(st.session_state.prompt_list):
        c_idx, c_text, c_act = st.columns([0.5, 8, 1.5])
        
        with c_idx:
            st.write(f"**#{i+1}**")
        
        with c_text:
            new_text = st.text_area(
                f"场景 {i+1} 描述", 
                value=item['text'], 
                key=f"p_{item['id']}", 
                height=70, 
                label_visibility="collapsed",
                placeholder=f"在此输入第 {i+1} 个画面的描述..."
            )
            item['text'] = new_text # 更新状态
        
        with c_act:
            # 润色按钮
            if st.button("✨ 润色", key=f"refine_{item['id']}", help="AI优化这段描述"):
                if not volc_api_key: st.toast("请先填API Key")
                else:
                    with st.spinner("优化中..."):
                        res = call_doubao_chat_refine(new_text, volc_api_key)
                        if "Error" not in res and res:
                            item['text'] = res
                            st.rerun()
            
            # 删除按钮 (保留至少一个)
            if len(st.session_state.prompt_list) > 1:
                if st.button("🗑️", key=f"del_{item['id']}"):
                    st.session_state.prompt_list.pop(i)
                    st.rerun()

    # 添加按钮
    if st.button("➕ 添加一个新画面"):
        st.session_state.prompt_list.append({"id": str(uuid.uuid4()), "text": ""})
        st.rerun()

    st.markdown("---")
    # 参考图放在下面，作为全局参考（简化逻辑）
    with st.expander("📸 上传参考图 (全局垫图/非必选)"):
        ref_file = st.file_uploader("参考图", type=['jpg', 'png'], label_visibility="collapsed")
        ref_b64 = process_uploaded_image(ref_file)

# --- Step 3: 底部操作栏 ---
st.write("")
col_btn, col_opt = st.columns([1, 4])
with col_btn:
    start_gen = st.button("🚀 批量生成图片", type="primary", use_container_width=True)

with col_opt:
    is_trans = st.checkbox("自动抠图 (透明背景)", help="生成后自动去除背景")

# === 核心生成逻辑 ===
if start_gen:
    if not volc_api_key:
        st.toast("❌ 请输入 API Key", icon="🔒")
    else:
        # 过滤空内容
        valid_prompts = [p for p in st.session_state.prompt_list if p['text'].strip()]
        
        if not valid_prompts:
            st.toast("❌ 请至少输入一个画面描述", icon="📝")
        else:
            total = len(valid_prompts)
            progress_bar = st.progress(0)
            
            with st.status(f"🎨 正在绘制 {total} 个画面...", expanded=True) as status:
                for idx, p_item in enumerate(valid_prompts):
                    p_text = p_item['text']
                    status.write(f"正在绘制 [{idx+1}/{total}]: {p_text[:20]}...")
                    
                    # 组装 Prompt
                    style_desc = f"一张{final_style}的插图。" if base_style != "自定义" else f"{final_style}。"
                    full_prompt = f"{style_desc}画面内容是：{p_text}。"
                    if is_trans: full_prompt += "，(白底:1.5)，无背景。"
                    
                    # 记录参数以便重绘
                    task_params = {
                        "prompt_raw": p_text,
                        "style": final_style,
                        "size": final_size_str,
                        "is_trans": is_trans,
                        "full_prompt": full_prompt
                    }
                    
                    # API 调用
                    img_urls = generate_image_doubao(full_prompt, final_size_str, volc_api_key, ref_b64)
                    
                    if img_urls:
                        final_imgs = []
                        # 抠图
                        if is_trans and HAS_REMBG:
                            status.write("✂️ 正在智能抠图...")
                            no_proxy = {"http": None, "https": None}
                            for u in img_urls:
                                try:
                                    r = requests.get(u, proxies=no_proxy, timeout=30)
                                    img = Image.open(io.BytesIO(r.content))
                                    final_imgs.append(remove(img))
                                except: final_imgs.append(u)
                        else:
                            final_imgs = img_urls
                        
                        # 存入历史
                        task_id = str(uuid.uuid4())
                        st.session_state.generated_history[task_id] = {
                            "params": task_params, # 存参数方便重绘
                            "images": final_imgs,
                            "time": time.strftime("%H:%M")
                        }
                    else:
                        status.write(f"❌ 第 {idx+1} 张生成失败")
                    
                    progress_bar.progress((idx + 1) / total)
                
                status.update(label="✅ 所有任务完成！", state="complete")
                time.sleep(1)
                st.rerun()

# ==========================================
# 3. 作品墙 (支持重绘)
# ==========================================

@st.fragment
def render_gallery():
    if st.session_state.generated_history:
        st.divider()
        st.subheader("🖼️ 作品墙")
        
        # 倒序遍历
        for task_id in list(st.session_state.generated_history.keys())[::-1]:
            item = st.session_state.generated_history[task_id]
            params = item.get("params", {})
            prompt_disp = params.get("prompt_raw", "未知描述")
            
            with st.container(border=True):
                # 顶部信息栏
                c1, c2, c3 = st.columns([6, 1, 0.5])
                with c1:
                    st.markdown(f"**📝 {prompt_disp}**")
                    st.caption(f"🕒 {item['time']} | 📐 {params.get('size')} | 🎨 {params.get('style')}")
                
                with c2:
                    # === 重绘功能 ===
                    if st.button("🔄 重绘", key=f"re_{task_id}", help="使用相同参数再画一次"):
                        if not volc_api_key: 
                            st.toast("请填写API Key")
                        else:
                            st.toast("🎨 正在重绘中...", icon="🖌️")
                            try:
                                # 重新调用生成
                                new_urls = generate_image_doubao(
                                    params['full_prompt'], 
                                    params['size'], 
                                    volc_api_key, 
                                    ref_b64 # 注意：重绘使用当前的参考图(如果有)
                                )
                                if new_urls:
                                    final_new = []
                                    if params['is_trans'] and HAS_REMBG:
                                        no_proxy = {"http": None, "https": None}
                                        for u in new_urls:
                                            try:
                                                r = requests.get(u, proxies=no_proxy, timeout=30)
                                                img = Image.open(io.BytesIO(r.content))
                                                final_new.append(remove(img))
                                            except: final_new.append(u)
                                    else:
                                        final_new = new_urls
                                    
                                    # 更新当前记录
                                    st.session_state.generated_history[task_id]['images'] = final_new
                                    st.session_state.generated_history[task_id]['time'] = time.strftime("%H:%M")
                                    st.rerun()
                            except Exception as e:
                                st.toast(f"重绘失败: {e}")

                with c3:
                    if st.button("🗑️", key=f"del_his_{task_id}"):
                        del st.session_state.generated_history[task_id]
                        st.rerun()
                
                # 图片展示区
                imgs = item['images']
                cols = st.columns(4)
                dl_list = []
                
                for i, img in enumerate(imgs):
                    with cols[i]:
                        st.image(img, use_container_width=True)
                        if st.checkbox("选图", key=f"chk_{task_id}_{i}"):
                            dl_list.append((i, img))
                
                # 下载区
                if dl_list:
                    buf = io.BytesIO()
                    with zipfile.ZipFile(buf, "w") as zf:
                        for idx, img_data in dl_list:
                            fname = f"img_{task_id[:4]}_{idx+1}.png"
                            if isinstance(img_data, str):
                                try:
                                    no_proxy = {"http": None, "https": None}
                                    c = requests.get(img_data, proxies=no_proxy).content
                                    zf.writestr(fname, c)
                                except: pass
                            else:
                                b = io.BytesIO()
                                img_data.save(b, format='PNG')
                                zf.writestr(fname, b.getvalue())
                    st.download_button("⬇️ 下载 ZIP", buf.getvalue(), f"download_{task_id[:4]}.zip", "application/zip", key=f"d_btn_{task_id}")

render_gallery()