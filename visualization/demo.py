"""V2 skeleton Mock fixture: synthetic, never model measurements."""
def fixture():
    return {'id':'technical_demo', 'format':'v2', 'skeleton':[
        {'seq':i,'week':i//2+1,'role':role,'kind':'dialogue','text':text}
        for i,(role,text) in enumerate([
            ('pm_lead','第一周的 Mock 提议。'),('dev_backend','第一周的 Mock 证据。'),
            ('pm_lead','第二幕才可见的 Mock 决定。'),('dev_backend','第二周的 Mock 接手。')])]}


def verification(fixture):
    return {'passed':True,'source':'mock'}
