# 单人神经换脸与人物锁定

## Windows 源码配置
按 README 配置 Python 3.11 和虚拟环境。以下步骤仅适用于源码目录。只使用本人或已获授权的素材。播放器不自动下载模型，权重不随仓库发布。先核实各上游的使用限制和许可，再自行获取下表文件。所有路径相对项目根目录，文件名区分大小写。模型在加载前校验 SHA-256。

轻量方式需前四项。前三项直接放在 face_assets 下。第四项下载到本地后，运行以下命令将原始分割模型转换为 128 像素输入，输出到 face_assets/face_parts.onnx。脚本不覆盖已有文件。转换说明及许可见 [parts-notice.txt](../face_assets/parts-notice.txt)。

```powershell
.venv/Scripts/python.exe -m pip install onnx==1.17.0
.venv/Scripts/python.exe prepare_face_parts.py model.onnx
```

身份生成研究模式另需最后两项，放在 face_assets/generation 下。使用支持 CUDA 的 NVIDIA 显卡和 Windows 源码环境自带的 Torch 动态库。单独安装 GPU 推理环境，不覆盖原有 CPU 环境。

```powershell
.venv/Scripts/python.exe -m pip install --no-deps --target .venv/face_cuda onnxruntime-gpu==1.23.2
```

|固定来源|保存位置或用途|字节|SHA-256|许可依据|
|---|---|---:|---|---|
|[YuNet](https://github.com/opencv/opencv_zoo/blob/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_detection_yunet/face_detection_yunet_2023mar.onnx)|yunet.onnx|232589|8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4|[MIT](../face_assets/LICENSE.txt)|
|[SFace](https://github.com/opencv/opencv_zoo/blob/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_recognition_sface/face_recognition_sface_2021dec.onnx)|sface.onnx|38696353|0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79|[Apache](../face_assets/sface-license.txt)|
|[网格](https://huggingface.co/naklitechie/face-landmarks-onnx/blob/575c33816c840c5b156398adb485e4f8d138adc2/face_landmarks.onnx)|face_landmarks.onnx|4920995|f38c3321ceffbc9e95103480ad38cc3f52e7e1bde2bcee7cd9355d0b9138ac0c|[Apache](../face_assets/mesh-license.txt)|
|[分割](https://huggingface.co/senty-au/selfie_multiclass_256x256-ONNX/blob/6db8421a7150ac20558f2c24675078eb3a1a04d0/onnx/model.onnx)|model.onnx|16454560|35ec1ecd9ee7f85073c99c00020b7f6751b69506eeacf683bc8665f6117f85b0|[说明](../face_assets/parts-notice.txt)|
|[ArcFace](https://huggingface.co/facefusion/models-3.0.0/blob/728b9659bd9691bf32cbf7f61af478d94b7ba81e/arcface_w600k_r50.onnx)|generation/identity.onnx|174388474|f1f79dc3b0b79a69f94799af1fffebff09fbd78fd96a275fd8f0cbbea23270d1|[上游限制](https://docs.facefusion.io/introduction/licenses)|
|[HyperSwap](https://huggingface.co/facefusion/models-3.3.0/blob/6271ab1c4619ceb2e534d65e0ec973f22a9aec38/hyperswap_1c_256.onnx)|generation/generator.onnx|402742682|5528c2d76fe9986c99d829278987ef9f3a630cb606db7628d02b57b330f406a5|[上游限制](https://docs.facefusion.io/introduction/licenses)|

## 身份生成研究模式

完成下方配置后双击「启动澄映身份生成研究.cmd」，只开启换脸，确认播放器显示「CPU + CUDA · 身份生成预览」。原启动入口仍保留轻量方式。若同时开启其他处理，例如补帧、修复、人声增强，会使用轻量预览并在状态栏标明。两种方式一次都只替换一个锁定人物。多人时最多对检测器返回的前六张脸核验身份，这不是同时换六个人的功能。选人时优先选择光线均匀、面部清楚的镜头。离场或身份不确定时会显示原片。

研究模式用 [ArcFace](https://huggingface.co/facefusion/models-3.0.0/blob/main/arcface_w600k_r50.onnx) 提取来源身份，用 [HyperSwap](https://huggingface.co/facefusion/models-3.3.0/blob/main/hyperswap_1c_256.onnx) 根据每帧画面生成 256 × 256 的脸和掩膜。保留大部分原唇部运动及部分眉眼纹理。大角度转头时逐渐保留原鼻尖到外轮廓，避免合成鼻翼和原轮廓同时可见。因此原片鼻形、表情和遮挡仍会影响相似度。窗口中的 4K 指原视频尺寸。

两个模型需放在 face_assets/generation 下，文件名分别为 identity.onnx 和 generator.onnx，按 SHA-256 校验。推理进程单独从 .venv/face_cuda 加载 onnxruntime-gpu 1.23.2，并调用本机 Torch 提供的 CUDA 和 cuDNN 动态库。仅在 Windows NVIDIA 环境验证。启用时需预热，显存不足、模型缺失或 CUDA 不可用时不能保证启动。ArcFace 有[非商业限制](https://docs.facefusion.io/introduction/licenses)，本机方案仅供非商业研究，未将生成权重和独立 CUDA 环境纳入发布包。

### 身份生成与轻量方式同帧对照

固定同一张虚构成年人照片和 Foreman 前 200 帧，双方均合成 185 帧。最后 15 帧离场或仅局部出画。SFace 余弦值不是百分比。唇距、眼睑、眉眼误差均以两眼外角距离归一化。

|指标|轻量方式|身份生成|
|---|---:|---:|
|SFace 相似度，185 帧|0.3531|0.4344|
|转头相似度，第 157 至 170 帧|0.2792|0.4350|
|唇距平均绝对误差|0.0263|0.0081|
|唇距相关系数|0.979|0.995|
|眼睑开合误差|0.0176|0.0103|
|两侧眉眼间距误差|0.0321 / 0.0192|0.0286 / 0.0239|

先试的生成方式相似度为 0.4085，侧脸为 0.4607。保留侧脸外轮廓后第 161、165 帧鼻翼双边减轻，侧脸分数略有回落。一侧眉眼相关性从轻量方式的 0.934 降至 0.835。第 154、155 帧手部遮挡抽样区域保持原像素。结果只代表这组素材。CUDA 图优化前后，200 帧对照图逐像素一致。

### 身份生成实播

Windows，i5-13600KF、RTX 4070 Ti。研究入口使用 Qt 软件显示，CUDA 推理、NVENC 编码，未改变系统设置。模型完成预热、播放器就绪后开始计时。流畅优先模式下身份生成的预读提高到 6 秒，起播阈值仍约 1 秒。检测、多人身份核验、前景分割、生成和混合按阶段并行。每帧生成使用独立输入，CUDA 图的固定显存由单个执行线程复用。多候选时仍逐人核验身份，最多三个核验线程，按检测顺序比较结果。

|片源，3840 × 2160|播放秒数 / 耗时|缓冲秒数|新增显示丢帧|合成 / 已处理|
|---|---:|---:|---:|---:|
|NASA 热真空测试，多人切镜，29.97 fps|292.226 / 292.219|0|0|244 / 8,772|
|NASA 日食眼镜发放，手部和行人遮挡，30 fps|72.033 / 73.156|1.234|5|492 / 2,172|
|UVG Beauty 连续近景压力测试，30 fps|120.067 / 120.891|0.953|5|3,788 / 3,788|

前两段均为连续实拍，未循环。以文件解码参数核实空间分辨率，未独立核查拍摄原始传感器数据。第一段使用 [NASA/Lacey Young 的 STORIE 实拍](https://commons.wikimedia.org/wiki/File:STORIE_Thermal_Vacuum_Test_at_NASA_Goddard_Space_Flight_Center_(SVS14874_060925_TVAC-Part1_4K_YouTube).webm)，原文件时长 292.978 秒，VP9，含设备、多人、护具和前景遮挡。先取 129.129 秒的目标，再从开头播放。每秒抽样一次，293 个时间点中 35 个检出人脸，8 个检出多人。优化前多人镜头缓冲 1.672 秒，优化后相同目标、相同合成数量，未观察到缓冲。

第二段为 [NASA/Jefferson Beck 的眼镜发放实拍](https://commons.wikimedia.org/wiki/File:Eclipse_Safety_B-Roll_2023_(SVS14453EclipseGlasses_JB_4k).webm)，60 fps 隔帧取样到 30 fps、无缩放重编码。选取第 14 秒的志愿者，73 个时间点有 47 个检出人脸，15 个检出多人。第三段使用[UVG](https://ultravideo.fi/dataset.html) 的 5 秒近景循环，单独衡量持续合成。后两项缓冲和新增丢帧均在前 5 秒内发生。未验证 4K 60 fps 实时合成。

合成计数来自最近一次进度上报，包括预读，可能漏掉尾部尚未上报的帧。它不能区分目标离场、背对镜头、漏检或误认，不能当作身份准确率。生成模式处理进程工作集约 1.8 GiB，专用显存抽样约 1.11 GiB，高于轻量模式。实测额外通过 1080p 的 17、1、26 秒跳转和锁定复用、90 帧音频标记同步，以及 22 项定向回归测试。

## 轻量方式与共用操作

按 README 从源码启动播放器，打开普通 SDR 视频。等目标人物清晰出现，进入画面增强面板，点「单人换脸 · 选择照片」。选一张本人或已获授权的 JPG、PNG 或 WebP 正面照片，建议光线均匀、嘴唇自然闭合。选择照片时视频会暂停。如果画面里有多张人脸，按画面从左到右选目标序号。要换人，先点「已锁定人物 · 关闭换脸」，再在新人物出现时重新选择。

恢复原片、清除画面增强或切换视频会清除选择。不要在播放期间移动原照片。人脸模板在本机内存中匹配，通过播放器与处理进程间的管道传递，不写入播放历史。左上角 FACE COMPOSITE 表示该帧执行了合成，预览期间禁用视频导出。

## 工作方式和边界

- YuNet 检测视频中的人脸，SFace 对齐并提取 128 维身份向量。单人且相邻帧位置、亮度和局部纹理一致时短时复用匹配结果，最多连续复用 5 帧。多人、重新出现、跳转或明显画面变化时重新核对目标。每帧最多核对 6 个候选人。分数接近、目标消失或无法确认身份时显示原片，保留锁定模板等待重现。相似长相、快速切镜和大面积遮挡仍可能导致短暂漏检或误配。
- MediaPipe 人脸网格提取 478 个关键点。侧脸按眼口高度修正裁剪，用平滑位移场驱动照片，极端转头时逐渐保留原片鼻部和远侧轮廓。眼神、部分唇缘和口腔来自原视频。该取舍可以避免鼻部纹理折叠，也会让大侧脸更像原人物。单张正脸照不含完整的侧面信息。
- 在对齐区域上并行运行人像分割和关键点网络。前景保护结合头发、身体、配饰等分类与帧差、色度和纹理。稳定区域的分割结果最多复用两帧，跳转或丢失目标后清除。手指、透明物体或长期静止的同色遮挡仍可能漏过。强光、虚焦和极端表情也可能产生局部边缘或暂时复原。
- 眼睑按开合程度保留原片睫毛与视线，眉毛跟随垂直运动。根据转头角度调整形变平滑程度，在局部纹理翻折处降低合成权重。身份来自照片纹理，神经网络负责定位、表情和分割，没有训练身份生成模型。
- 单开换脸时避免加载 Torch，在普通限幅 YUV420 视频上使用最长边不超过 960 像素的分析画面，仅混合原始分辨率的局部区域和标识。源照采用最高 512 像素的局部纹理。4K 播放不等于生成了 4K 原生人脸。全范围、非 YUV420 或叠加其他视频增强时可能走更慢的路径。
- Windows 换脸期间，播放器及单独换脸的处理进程通过 [SetProcessInformation](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setprocessinformation) 请求前台执行速度，停止增强时恢复播放器原有调度。未改系统电源计划、优先级或 CPU 亲和性。预览流使用 1 MiB 输出管道，流畅优先模式下仅换脸预览流使用约 1 秒启动缓冲、4 秒预读。
- 仅换脸且使用并行 NVENC 时，预取一帧解码数据，按帧提交局部混合与编码，按原顺序输出。性能面板的解码耗时为等待预取时间，人脸耗时不含异步的原分辨率混合，编码封装包含等待混合及管道写入。不能把这些耗时相加当成单帧延迟。
