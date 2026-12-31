from net import T,network,F
T.manual_seed(8714)
device='cuda' if T.cuda.is_available() else 'cpu'
model=network('repair').to(device)
opt=T.optim.Adam(model.parameters(),lr=.002)
for i in range(1600):
    k=4+i%5
    x=F.interpolate(T.rand(16,1,7+i%9,7+i%9,device=device),size=k*9,mode='bicubic').clamp(0,1)
    def sample(t):
        moved=T.roll(x,t,3)
        return F.interpolate(F.avg_pool2d(moved,k),scale_factor=k,mode='nearest')
    y=sample(0)
    d=i%7-3
    inputs=T.cat([sample(-d),y,sample(d)],1)
    output=y+model(inputs)
    loss=F.mse_loss(output,x)
    opt.zero_grad()
    loss.backward()
    opt.step()
T.save(model.cpu().state_dict(),'models/repair.pt')
print(loss.item())
