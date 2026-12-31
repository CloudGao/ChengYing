"""Host-only Chat Completions configuration. Settings never contain an API key."""
import json
import math
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox,QComboBox,QDialog,QDoubleSpinBox,QFormLayout,
    QHBoxLayout,QLabel,QLineEdit,QMessageBox,QPushButton,QScrollArea,QWidget,QVBoxLayout)
import vault
from translation_service import endpoint


def profile(url,model,rates):
    if (type(url)!=str or not url.isascii() or not 1<=len(url)<=1024 or
            type(model)!=str or not model.strip() or len(model)>160 or not model.isprintable()):
        raise ValueError('请填写完整 ASCII 服务地址与模型名')
    endpoint(url)
    if type(rates)!=list or len(rates)!=2 or not all(
            type(n) in (float,int) and 0<=n<=1000000 and math.isfinite(n) for n in rates):
        raise ValueError('单价无效')
    return dict(url=url,model=model,rates=rates)


def saved_profiles(settings):
    try:
        data=json.loads(settings.value('translation/services','[]'))
        if isinstance(data,list) and len(data)<=50:
            return [profile(**entry) for entry in data]
    except (ValueError,TypeError,RecursionError): pass
    return []


class ServiceDialog(QDialog):
    def __init__(self,parent,settings,private):
        super().__init__(parent)
        self.settings=settings
        self.private=private
        self.testing=False
        self.setWindowTitle('翻译服务')
        self.resize(540,460)
        outer=QVBoxLayout(self)
        scroll=QScrollArea()
        scroll.setWidgetResizable(True)
        body=QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        layout=QVBoxLayout(body)
        form=QFormLayout()
        layout.addLayout(form)
        self.listing=QComboBox()
        self.listing.setMinimumContentsLength(26)
        self.listing.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.listing.addItem('本次配置')
        for entry in saved_profiles(settings):
            self.listing.addItem(entry['model']+' · '+entry['url'],entry)
        form.addRow('已保存',self.listing)
        self.url=QLineEdit()
        self.url.setPlaceholderText('https://…/v1/chat/completions')
        self.url.setMaxLength(1024)
        self.url.setToolTip("地址会随配置保存在本机，请勿把密钥填入地址或模型名")
        self.model=QLineEdit()
        self.model.setMaxLength(160)
        form.addRow('完整地址',self.url)
        form.addRow('模型名',self.model)
        self.key=QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText('仅本次使用，可留空')
        self.stored=QCheckBox('发送授权后，读取此地址与模型的系统密钥')
        self.stored.toggled.connect(self.toggle)
        form.addRow('API Key',self.key)
        form.addRow(self.stored)
        self.prices=[]
        for label in ('输入单价','输出单价'):
            field=QDoubleSpinBox()
            field.setRange(0,1000000)
            field.setDecimals(5)
            field.setSuffix(' 元 / 百万 tokens')
            field.setSpecialValueText('0')
            self.prices.append(field)
            form.addRow(label,field)
        self.hint=QLabel('单价选填。仅按服务返回的完整用量明细估算，未计阶梯价与折扣。')
        self.hint.setTextFormat(Qt.PlainText)
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        def row(items,container=layout):
            line=QHBoxLayout()
            for title,fn in items:
                b=QPushButton(title)
                b.setAutoDefault(False)
                b.clicked.connect(fn)
                line.addWidget(b)
            container.addLayout(line)
        if not private:
            row([('保存配置',self.save),('移除配置',self.remove),
                 ('保存密钥…',lambda:self.manage('save')),('删除密钥…',lambda:self.manage('delete'))])
        else: layout.addWidget(QLabel('隐私模式 · 本次无法保存或删除配置与密钥'))
        row([('取消',self.reject),('测试连接…',lambda:self.finish(True)),
             ('翻译字幕…',lambda:self.finish(False))],outer)
        self.listing.currentIndexChanged.connect(self.load)
        self.url.textChanged.connect(self.resetKey)
        self.model.textChanged.connect(self.resetKey)

    def toggle(self,checked):
        self.key.clear()
        self.key.setEnabled(not checked)

    def resetKey(self):
        self.stored.setChecked(False)
        self.key.clear()

    def load(self,index):
        data=self.listing.itemData(index) or dict(url='',model='',rates=[0,0])
        self.url.setText(data['url'])
        self.model.setText(data['model'])
        self.resetKey()
        for field,n in zip(self.prices,data['rates']): field.setValue(n)

    def current(self):
        try: return profile(self.url.text().strip(),self.model.text().strip(),[f.value() for f in self.prices])
        except ValueError as exc: self.hint.setText(str(exc))

    def persist(self):
        rows=[self.listing.itemData(i) for i in range(1,self.listing.count())]
        self.settings.setValue('translation/services',json.dumps(rows))
        self.settings.sync()
        if self.settings.status()!=self.settings.Status.NoError:
            self.hint.setText('配置写入失败，请检查设置目录')
            return False
        return True

    def save(self):
        if self.private: return
        entry=self.current()
        if not entry: return
        name=entry['model']+' · '+entry['url']
        i=self.listing.findText(name)
        if i<0:
            if self.listing.count()>50: return self.hint.setText('最多保存 50 个配置')
            self.listing.addItem(name,entry)
            i=self.listing.count()-1
        else: self.listing.setItemData(i,entry)
        self.listing.blockSignals(True)
        self.listing.setCurrentIndex(i)
        self.listing.blockSignals(False)
        if self.persist(): self.hint.setText('已保存地址、模型与单价。密钥需单独保存。')

    def remove(self):
        if self.private: return
        i=self.listing.currentIndex()
        if i<=0: return
        self.listing.setCurrentIndex(0)
        self.listing.removeItem(i)
        if self.persist(): self.hint.setText('配置已移除。系统密钥需单独删除。')

    def manage(self,action):
        if self.private: return
        data=self.current()
        if not data: return
        if action=='save' and not vault.valid_key(self.key.text()):
            return self.hint.setText('请先输入有效密钥')
        title='保存或覆盖系统密钥' if action=='save' else '删除系统密钥'
        prompt=QMessageBox(self)
        prompt.setTextFormat(Qt.PlainText)
        prompt.setText(f"{title}？\n{data['url']}\n{data['model']}")
        prompt.setStandardButtons(QMessageBox.Yes|QMessageBox.No)
        prompt.setDefaultButton(QMessageBox.No)
        if prompt.exec()!=QMessageBox.Yes: return
        try: vault.access(action,data['url'],data['model'],self.key.text() if action=='save' else '')
        except (ValueError,vault.VaultError) as exc: return self.hint.setText(str(exc))
        self.resetKey()
        self.stored.setChecked(action=='save')
        self.hint.setText('密钥已保存' if action=='save' else '密钥已删除')

    def finish(self,testing):
        data=self.current()
        if not data: return
        if self.key.text() and not vault.valid_key(self.key.text()):
            return self.hint.setText('密钥过长或含非法字符')
        self.testing=testing
        self.selection=data
        self.accept()
