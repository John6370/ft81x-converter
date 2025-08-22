
import io
import base64
import zipfile
import streamlit as st
from PIL import Image, ImageOps, ImagePalette

TARGET_W, TARGET_H = 800, 480

st.set_page_config(page_title="FT81x Image Converter (800×480)", layout="wide")
st.title("FT81x Image Converter (800×480)")

with st.sidebar:
    st.header("Resize")
    mode = st.selectbox("Resize mode", ["Fit (letterbox)", "Fill (crop)", "Stretch"], index=0)
    bg_hex = st.color_picker("Background (for Fit)", "#000000")
    st.header("Output")
    fmt = st.selectbox("Pixel format", ["ARGB1555 (LE)","RGB565 (LE)","BGR565 (LE)","ARGB4444 (LE)"], index=0)
    do_byteswap = st.checkbox("Byte-swap 16-bit words (simulate BE files)", value=False)
    alpha_thr = st.slider("Alpha threshold (for ARGB1555)", 0, 255, 128, 1)
    st.caption("ARGB1555 uses 1-bit alpha (0 or 1).")
    st.header("Dithering")
    dith = st.selectbox("Dithering", ["None","Floyd-Steinberg"], index=0)
    st.caption("Dithering can reduce banding when quantizing to 16-bit formats.")
    st.header("Batch")
    make_zip = st.checkbox("Batch: produce ZIP of outputs when multiple files uploaded", value=True)

def hex_to_rgba(hex_color):
    hex_color = hex_color.lstrip('#')
    r = int(hex_color[0:2], 16)
    g = int(hex_color[2:4], 16)
    b = int(hex_color[4:6], 16)
    return (r, g, b, 255)

def resize_image(img, mode, bg_color=(0,0,0,0)):
    if mode == "Fit (letterbox)":
        canvas = Image.new("RGBA", (TARGET_W, TARGET_H), bg_color)
        src = img.convert("RGBA")
        src_ratio = src.width / src.height
        tgt_ratio = TARGET_W / TARGET_H
        if src_ratio > tgt_ratio:
            new_w = TARGET_W
            new_h = int(round(TARGET_W / src_ratio))
        else:
            new_h = TARGET_H
            new_w = int(round(TARGET_H * src_ratio))
        resized = src.resize((new_w, new_h), Image.LANCZOS)
        x = (TARGET_W - new_w)//2
        y = (TARGET_H - new_h)//2
        canvas.paste(resized, (x, y), resized)
        return canvas
    elif mode == "Fill (crop)":
        return ImageOps.fit(img.convert("RGBA"), (TARGET_W, TARGET_H), Image.LANCZOS, centering=(0.5,0.5))
    elif mode == "Stretch":
        return img.convert("RGBA").resize((TARGET_W, TARGET_H), Image.LANCZOS)
    else:
        raise ValueError("Unknown mode")

def dither_to_16bpc_rgba(img, dither):
    # Optional preprocessing: apply Floyd-Steinberg dithering by converting to a 5-6-5 palette proxy.
    if dither != "Floyd-Steinberg":
        return img
    # Build a 5-6-5 palette approximator in RGB, then map back to RGBA with original alpha
    rgb = img.convert("RGB")
    # Quantize to 256-color adaptive palette with dithering (approximate FS effect)
    q = rgb.convert("P", palette=Image.ADAPTIVE, colors=256, dither=Image.FLOYDSTEINBERG)
    back = q.convert("RGB")
    r, g, b, a = img.split()
    return Image.merge("RGBA", (back.split()[0], back.split()[1], back.split()[2], a))

def to_argb1555_le(img_rgba, alpha_threshold=128, byteswap=False):
    px = img_rgba.convert("RGBA").load()
    out = bytearray(TARGET_W * TARGET_H * 2)
    i = 0
    for y in range(TARGET_H):
        for x in range(TARGET_W):
            r,g,b,a = px[x,y]
            A1 = 1 if a >= alpha_threshold else 0
            R5 = r >> 3
            G5 = g >> 3
            B5 = b >> 3
            word = (A1<<15)|(R5<<10)|(G5<<5)|B5
            lo = word & 0xFF; hi = (word>>8)&0xFF
            if byteswap:
                out[i] = hi; out[i+1] = lo
            else:
                out[i] = lo; out[i+1] = hi
            i += 2
    return bytes(out)

def to_rgb565_le(img_rgba, bgr=False, byteswap=False):
    px = img_rgba.convert("RGBA").load()
    out = bytearray(TARGET_W * TARGET_H * 2)
    i = 0
    for y in range(TARGET_H):
        for x in range(TARGET_W):
            r,g,b,_ = px[x,y]
            if bgr:
                r, b = b, r
            R5 = r >> 3
            G6 = g >> 2
            B5 = b >> 3
            word = (R5<<11)|(G6<<5)|B5
            lo = word & 0xFF; hi = (word>>8)&0xFF
            if byteswap:
                out[i] = hi; out[i+1] = lo
            else:
                out[i] = lo; out[i+1] = hi
            i += 2
    return bytes(out)

def to_argb4444_le(img_rgba, byteswap=False):
    px = img_rgba.convert("RGBA").load()
    out = bytearray(TARGET_W * TARGET_H * 2)
    i = 0
    for y in range(TARGET_H):
        for x in range(TARGET_W):
            r,g,b,a = px[x,y]
            A4 = a >> 4
            R4 = r >> 4
            G4 = g >> 4
            B4 = b >> 4
            word = (A4<<12)|(R4<<8)|(G4<<4)|B4
            lo = word & 0xFF; hi = (word>>8)&0xFF
            if byteswap:
                out[i] = hi; out[i+1] = lo
            else:
                out[i] = lo; out[i+1] = hi
            i += 2
    return bytes(out)

def convert_one(pil_img, settings):
    bg_rgba = hex_to_rgba(settings["bg_hex"])
    resized = resize_image(pil_img, settings["mode"], bg_rgba)
    processed = dither_to_16bpc_rgba(resized, settings["dith"])

    if settings["fmt"].startswith("ARGB1555"):
        raw = to_argb1555_le(processed, settings["alpha_thr"], byteswap=settings["byteswap"])
        ext = ".argb1555"
    elif settings["fmt"].startswith("RGB565"):
        bgr = ("BGR" in settings["fmt"])
        raw = to_rgb565_le(processed, bgr=bgr, byteswap=settings["byteswap"])
        ext = ".rgb565" if not bgr else ".bgr565"
    elif settings["fmt"].startswith("ARGB4444"):
        raw = to_argb4444_le(processed, byteswap=settings["byteswap"])
        ext = ".argb4444"
    else:
        raise ValueError("Unsupported format")

    # also prepare PNG preview
    png_buf = io.BytesIO()
    processed.save(png_buf, format="PNG")
    return processed, raw, ext, png_buf.getvalue()

uploads = st.file_uploader("Upload image(s)", type=["png","jpg","jpeg","bmp","tif","tiff","webp"], accept_multiple_files=True)

if uploads:
    settings = dict(mode=mode, bg_hex=bg_hex, fmt=fmt, byteswap=do_byteswap, alpha_thr=alpha_thr, dith=dith)

    if len(uploads) == 1:
        src = Image.open(uploads[0])
        col1, col2 = st.columns(2)
        with col1:
            st.subheader("Original")
            st.image(src, caption=f"{src.width}×{src.height}")
        with col2:
            out_img, raw, ext, png_bytes = convert_one(src, settings)
            st.subheader("Converted Preview (800×480)")
            st.image(out_img, caption=f"{fmt} {'(byteswapped)' if do_byteswap else ''}")
            st.download_button("⬇️ Download PNG Preview", data=png_bytes, file_name="converted_800x480.png", mime="image/png")
            st.download_button(f"⬇️ Download RAW {fmt}", data=raw, file_name=f"converted_800x480{ext}", mime="application/octet-stream")
            st.caption(f"RAW size: {len(raw)} bytes (expected {TARGET_W*TARGET_H*2}).")
    else:
        # batch
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as z:
            for f in uploads:
                try:
                    img = Image.open(f)
                    out_img, raw, ext, png_bytes = convert_one(img, settings)
                    base = f.name.rsplit(".",1)[0]
                    z.writestr(f"{base}_800x480.png", png_bytes)
                    z.writestr(f"{base}_800x480{ext}", raw)
                except Exception as e:
                    z.writestr(f"{f.name}_ERROR.txt", str(e))
        st.success(f"Batch processed {len(uploads)} file(s).")
        st.download_button("⬇️ Download ZIP", data=zbuf.getvalue(), file_name="ft81x_converted_batch.zip", mime="application/zip")
else:
    st.info("Upload one or more images to begin.")
