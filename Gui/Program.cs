using System.Diagnostics;
using System.Globalization;
using System.Reflection;
using System.Text;
using System.Text.Json;

internal static class Program
{
    [STAThread]
    static void Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        Application.Run(new ToolWindow(args.FirstOrDefault()));
    }
}

internal sealed class ToolWindow : Form
{
    const string Product = "Universal Mosaic Remover";
    static readonly string[] Codes = ["zh","ja","en","ko"];
    static readonly string Settings = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"UniversalMosaicRemover","language.txt");
    readonly Dictionary<string,string[]> words = new();
    readonly Dictionary<Control,string> bindings = new();
    readonly TextBox game = new();
    readonly ComboBox lang = new() { DropDownStyle = ComboBoxStyle.DropDownList, Width = 132 };
    readonly TextBox report = new() { Multiline=true,ReadOnly=true,Dock=DockStyle.Fill,ScrollBars=ScrollBars.Both,WordWrap=false,BorderStyle=BorderStyle.None };
    readonly TableLayoutPanel panel = new() { Dock=DockStyle.Fill,ColumnCount=1,RowCount=5,Padding=new Padding(22,15,22,15) };
    readonly List<JsonElement> events = new();
    readonly Label status = new() { AutoSize=true,Anchor=AnchorStyles.Left };
    readonly List<Button> buttons = new();
    readonly string home;
    string state="ready", diagnostic="";
    int language;
    bool busy;
    sealed record Entry(string Id,string Name,string Path,string Category,bool Writable,bool Shader,string Method,string? ReferenceKind=null,string? Strategy=null);
    readonly Dictionary<string,Entry> catalog = new();
    readonly HashSet<string> chosen = new();
    readonly ListView shaders = new(){Dock=DockStyle.Fill,View=View.Details,CheckBoxes=true,FullRowSelect=true,HideSelection=false};
    readonly TextBox search = new(){Dock=DockStyle.Fill};
    readonly CheckBox showAll = new(){AutoSize=true};
    readonly Label selectionCount = new(){AutoSize=true};
    readonly ComboBox renderer=new(){DropDownStyle=ComboBoxStyle.DropDownList,Width=220,Visible=false};
    Button launchGame=null!, buildPak=null!;
    string scannedData="";
    bool filling;

    public ToolWindow(string? initial)
    {
        string baseDir=AppContext.BaseDirectory;
        home=Directory.Exists(Path.Combine(baseDir,"runtime","src")) ? Path.Combine(baseDir,"runtime") : baseDir;
        using var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("Strings.tsv")!;
        using var reader=new StreamReader(stream);
        while(reader.ReadLine() is { } line) {
            var cells=line.Split('\t');
            if(cells.Length!=5) throw new InvalidDataException(line);
            words.Add(cells[0], cells[1..]);
        }
        Text=Product;
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        AutoScaleMode=AutoScaleMode.Dpi;
        Font=new Font("Segoe UI",10);
        BackColor=Color.FromArgb(244,248,248);
        ClientSize=new Size(880,600); MinimumSize=new Size(720,495);
        StartPosition=FormStartPosition.CenterScreen;
        panel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
        for(int i=0;i<5;i++) panel.RowStyles.Add(i==4 ? new RowStyle(SizeType.Percent,100) : new RowStyle(SizeType.AutoSize));
        Controls.Add(panel);
        var header = new TableLayoutPanel {Dock=DockStyle.Top,AutoSize=true,ColumnCount=4,Margin=new Padding(0,0,0,15)};
        header.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        header.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
        header.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        header.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        header.Controls.Add(new PictureBox{Image=Icon?.ToBitmap(),SizeMode=PictureBoxSizeMode.Zoom,Size=new Size(38,38),Margin=new Padding(0,2,9,0)},0,0);
        header.Controls.Add(new Label {Text=Product,AutoSize=true,Anchor=AnchorStyles.Left,Font=new Font("Segoe UI",17,FontStyle.Bold),ForeColor=Color.FromArgb(18,50,59)},1,0);
        header.Controls.Add(LabelFor("language"),2,0);
        lang.Items.AddRange(["简体中文","日本語","English","한국어"]);header.Controls.Add(lang,3,0);
        panel.Controls.Add(header,0,0);
        FolderRow(game,"game",1,true);
        var actions=new FlowLayoutPanel {Dock=DockStyle.Top,AutoSize=true,WrapContents=true,Margin=new Padding(0,12,0,10)};
        foreach(var key in new[]{"scan","apply","restore","restoreAll"}) {
            var button=ButtonFor(key);
            if(key=="apply"){button.BackColor=Color.FromArgb(18,99,91);button.ForeColor=Color.White;}
            button.Click+=async (_,_)=>await Run(key);
            actions.Controls.Add(button);
        }
        panel.Controls.Add(actions,0,2);
        actions.Controls.Add(renderer);
        launchGame=ButtonFor("launchRhi");
        launchGame.Visible=false;
        launchGame.Click+=async (_,_)=>await Run(renderer.SelectedIndex==1?"dx11":"launch");
        actions.Controls.Add(launchGame);
        buildPak=ButtonFor("buildPak");
        buildPak.Visible=false;
        buildPak.Click+=async (_,_)=>{if(ImportTarget() is { } target)await ImportMaterial(target);};
        actions.Controls.Add(buildPak);
        var resultHeader=new TableLayoutPanel{Dock=DockStyle.Top,AutoSize=true,ColumnCount=2};
        resultHeader.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
        resultHeader.Controls.Add(LabelFor("results"),0,0); resultHeader.Controls.Add(status,1,0);
        panel.Controls.Add(resultHeader,0,3);
        var surface=new Panel{Dock=DockStyle.Fill,BackColor=Color.White,Padding=new Padding(12)};
        var layout=new TableLayoutPanel{Dock=DockStyle.Fill,ColumnCount=1,RowCount=3};
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));layout.RowStyles.Add(new RowStyle(SizeType.Percent,72));layout.RowStyles.Add(new RowStyle(SizeType.Percent,28));
        var filters=new TableLayoutPanel{Dock=DockStyle.Top,AutoSize=true,ColumnCount=3};
        filters.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));filters.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));filters.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        filters.Controls.Add(search,0,0);filters.Controls.Add(showAll,1,0);filters.Controls.Add(selectionCount,2,0);
        foreach(var width in new[]{205,105,130,440})shaders.Columns.Add("",width);
        layout.Controls.Add(filters,0,0);layout.Controls.Add(shaders,0,1);layout.Controls.Add(report,0,2);
        surface.Controls.Add(layout);panel.Controls.Add(surface,0,4);
        search.TextChanged+=(_,_)=>FillList();showAll.CheckedChanged+=(_,_)=>FillList();
        var cookedMenu=new ContextMenuStrip();
        shaders.ContextMenuStrip=cookedMenu;
        shaders.MouseDown+=(_,e)=>{
            if(e.Button!=MouseButtons.Right)return;
            shaders.SelectedItems.Clear();
            if(shaders.GetItemAt(e.X,e.Y) is { } row)row.Selected=true;
        };
        cookedMenu.Opening+=(_,e)=>{
            cookedMenu.Items.Clear();
            if(busy || shaders.SelectedItems.Count!=1){e.Cancel=true;return;}
            var id=((Entry)shaders.SelectedItems[0].Tag!).Id;
            var package=id.Split('.')[0];
            var info=events.FirstOrDefault(v=>v.GetProperty("kind").GetString()=="cookedEditor");
            if(info.ValueKind==JsonValueKind.Undefined || !info.GetProperty("targets").EnumerateArray().Any(t=>t.ToString()==package)){e.Cancel=true;return;}
            if(info.GetProperty("readable").EnumerateArray().Any(t=>t.ToString()==package))
                cookedMenu.Items.Add(T("exportCooked"),null,async (_,_)=>{
                    using var dialog=new FolderBrowserDialog{Description=T("exportCooked")};
                    if(dialog.ShowDialog(this)==DialogResult.OK)await Run("exportCooked",package,dialog.SelectedPath);
                });
            cookedMenu.Items.Add(T("replaceCooked"),null,async (_,_)=>await ImportMaterial(package));
        };
        shaders.ItemCheck+=(_,e)=>{
            if(filling)return;
            var entry=(Entry)shaders.Items[e.Index].Tag!;
            if((!entry.Writable && !entry.Shader) || busy){e.NewValue=e.CurrentValue;return;}
            if(e.NewValue==CheckState.Checked)chosen.Add(entry.Id);else chosen.Remove(entry.Id);
            UpdateSelection();
        };
        game.TextChanged+=(_,_)=>{events.Clear();catalog.Clear();chosen.Clear();scannedData="";state="ready";if(lang.SelectedIndex>=0){FillList();Render();}};
        game.Text=initial??"";
        string choice=CultureInfo.CurrentUICulture.TwoLetterISOLanguageName;
        try { if(File.Exists(Settings)) choice=File.ReadAllText(Settings).Trim(); } catch(IOException) {}
        lang.SelectedIndex=Array.IndexOf(Codes,choice) is var idx && idx>=0 ? idx : 2;
        lang.SelectedIndexChanged+=(_,_)=> {
            SetLanguage();
            try { Directory.CreateDirectory(Path.GetDirectoryName(Settings)!); File.WriteAllText(Settings,Codes[language]); } catch(IOException) {} catch(UnauthorizedAccessException) {}
        };
        SetLanguage();
        var updateLifetime = new CancellationTokenSource();
        FormClosed += (_,_) => { updateLifetime.Cancel(); updateLifetime.Dispose(); };
        Shown += async (_,_) => {
            var current = typeof(ToolWindow).Assembly.GetName().Version!;
            var update = await ReleaseChecker.CheckAsync(current, updateLifetime.Token);
            if (update == null || IsDisposed || Disposing) return;
            var message = string.Format(T("updatePrompt"), current.ToString(3), update.Tag);
            if (MessageBox.Show(this, message, T("updateTitle"), MessageBoxButtons.YesNo,
                MessageBoxIcon.Information) != DialogResult.Yes) return;
            try { Process.Start(new ProcessStartInfo(update.Download.AbsoluteUri){UseShellExecute=true}); }
            catch (System.ComponentModel.Win32Exception) { MessageBox.Show(this, update.Download.AbsoluteUri, T("updateTitle")); }
        };
        Shown+=async (_,_)=>{if(!string.IsNullOrWhiteSpace(game.Text)) await Run("scan");};
        FormClosing+=(_,e)=>e.Cancel=busy;
    }

    string T(string key)=>words[key][language];
    Label LabelFor(string key) {
        var c=new Label{AutoSize=true,Anchor=AnchorStyles.Left,Margin=new Padding(0,5,9,4)};
        bindings[c]=key;return c;
    }
    Button ButtonFor(string key) {
        var b=new Button{AutoSize=true,Padding=new Padding(10,3,10,3),BackColor=Color.White,FlatStyle=FlatStyle.Flat,Margin=new Padding(0,2,8,2)};
        b.FlatAppearance.BorderColor=Color.FromArgb(184,204,203);
        bindings[b]=key;buttons.Add(b);return b;
    }
    void FolderRow(TextBox field,string label,int row,bool scan)
    {
        var line=new TableLayoutPanel{AutoSize=true,Dock=DockStyle.Top,ColumnCount=2,Margin=new Padding(0,0,0,3)};
        line.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));line.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        var title=LabelFor(label);line.Controls.Add(title,0,0);line.SetColumnSpan(title,2);
        field.Anchor=AnchorStyles.Left|AnchorStyles.Right; field.AllowDrop=true;
        line.Controls.Add(field,0,1);var button=ButtonFor("browse");line.Controls.Add(button,1,1);
        button.Click+=async (_,_)=> {
            using var dialog=new FolderBrowserDialog{UseDescriptionForTitle=true,Description=T(label)};
            if(Directory.Exists(field.Text)) dialog.SelectedPath=field.Text;
            if(dialog.ShowDialog(this)==DialogResult.OK) await SelectPath(field,dialog.SelectedPath,scan);
        };
        field.KeyDown+=async (_,e)=> {
            if(e.KeyCode==Keys.Enter){e.SuppressKeyPress=true;await SelectPath(field,field.Text,scan);}
        };
        line.AllowDrop=true;
        foreach(Control target in new Control[]{field,line,title}) {
            target.AllowDrop=true;
            target.DragEnter+=(_,e)=>e.Effect=!busy&&Dropped(e.Data)!=null&&(e.AllowedEffect&DragDropEffects.Copy)!=0?DragDropEffects.Copy:DragDropEffects.None;
            target.DragDrop+=async (_,e)=>{if(!busy && Dropped(e.Data) is string path) await SelectPath(field,path,scan);};
        }
        panel.Controls.Add(line,0,row);
    }
    internal static string? Dropped(IDataObject? data) =>
        data?.GetData(DataFormats.FileDrop) is string[] {Length:1} paths && MayBeDirectory(paths[0]) ? paths[0] : null;

    static bool MayBeDirectory(string path)
    {
        if(string.IsNullOrWhiteSpace(path))return false;
        if(path.Length==2 && char.IsAsciiLetter(path[0]) && path[1]==':')return true;
        if(Directory.Exists(path))return true;
        // Let the backend resolve a mapped share or report its Windows error.
        return Path.IsPathFullyQualified(path) && !File.Exists(path);
    }

    static string GamePath(string path)
    {
        path=path.Trim().Trim('"');
        if(path.Length==2 && char.IsAsciiLetter(path[0]) && path[1]==':')path+=Path.DirectorySeparatorChar;
        return Path.GetFullPath(path);
    }

    async Task SelectPath(TextBox field,string path,bool scan)
    {
        if(busy)return;
        path=path.Trim().Trim('"');
        if(!MayBeDirectory(path)){state="bad";Render();return;}
        field.Text=GamePath(path);
        if(scan)await Run("scan");
    }
    void SetLanguage()
    {
        language=lang.SelectedIndex;
        foreach(var binding in bindings) binding.Key.Text=T(binding.Value);
        game.PlaceholderText=T("drop");
        search.PlaceholderText=T("searchAssets");showAll.Text=T("allAssets");
        int mode=Math.Max(renderer.SelectedIndex,0);
        renderer.Items.Clear();renderer.Items.AddRange([T("rendererDefault"),T("rendererFallback")]);renderer.SelectedIndex=mode;
        int col=0;foreach(var key in new[]{"assetName","classification","editState","assetPath"})shaders.Columns[col++].Text=T(key);
        FillList();
        game.AccessibleName=T("game");lang.AccessibleName=T("language");report.AccessibleName=T("results");
        Render();
    }

    string? ImportTarget(){
        var candidates=catalog.Values.Where(e=>e.Category=="pakCandidate" && e.Writable).ToArray();
        var selected=candidates.Where(e=>chosen.Contains(e.Id)).ToArray();
        if(selected.Length==1)return selected[0].Id;
        return candidates.Length==1 ? candidates[0].Id : null;
    }
    async Task ImportMaterial(string package){
        using var dialog=new OpenFileDialog{Title=T("replaceCooked")+" · "+package,Filter="Cooked Unreal (*.uasset, *.pak, *.json)|*.uasset;*.pak;*.json"};
        if(dialog.ShowDialog(this)==DialogResult.OK)await Run("replaceCooked",package,dialog.FileName);
    }

    void UpdateSelection(){
        buildPak.Enabled=!busy && ImportTarget()!=null;
        selectionCount.Text=T("selectedCount")+" "+chosen.Count;
        buttons.First(b=>bindings[b]=="apply").Enabled=!busy && chosen.Any(id=>catalog[id].Category!="pakCandidate");
    }
    void FillList(){
        filling=true;shaders.BeginUpdate();
        try{
            shaders.Items.Clear();shaders.Groups.Clear();
            shaders.ShowGroups=catalog.Values.Any(e=>e.ReferenceKind!=null);
            var term=search.Text.Trim();
            foreach(var entry in catalog.Values.OrderBy(e=>e.Category switch {"recommended"=>0,"meshReference"=>1,"componentReference"=>2,"suspect"=>3,_=>4}).ThenBy(e=>e.Name,StringComparer.OrdinalIgnoreCase)){
                if(term.Length==0 && !showAll.Checked && entry.Category=="otherAsset" && !chosen.Contains(entry.Id))continue;
                if(term.Length>0 && !(entry.Name+" "+entry.Path+" "+(entry.Strategy==null?"":T(entry.Strategy))).Contains(term,StringComparison.OrdinalIgnoreCase))continue;
                var item=new ListViewItem(entry.Strategy==null?entry.Name:T(entry.Strategy)){Tag=entry,Checked=chosen.Contains(entry.Id),ForeColor=entry.Writable||entry.Shader?SystemColors.WindowText:SystemColors.GrayText};
                if(shaders.ShowGroups){
                    var group=shaders.Groups[entry.Category] ?? shaders.Groups.Add(entry.Category,T(entry.Category));
                    item.Group=group;
                }
                item.SubItems.Add(T(entry.ReferenceKind ?? entry.Category));item.SubItems.Add(T(entry.Method));item.SubItems.Add(entry.Path);shaders.Items.Add(item);
            }
        }finally{shaders.EndUpdate();filling=false;}
        UpdateSelection();
    }
    void LoadCatalog(){
        catalog.Clear();chosen.Clear();
        void Add(string id,string name,string path,string category,bool writable,bool shader=false,bool disable=false){
            catalog[id]=new(id,name,path,category,writable,shader,disable?"disablePasses":writable?"canEdit":shader?"noShaderRule":"inspectOnly");
            if(writable && !disable && category=="recommended")chosen.Add(id);
        }
        foreach(var ev in events){
            switch(ev.GetProperty("kind").GetString()){
                case "game":scannedData=ev.GetProperty("data").ToString();break;
                case "unity":
                    foreach(var row in ev.GetProperty("rows").EnumerateArray()){
                        int rank=row.GetProperty("rank").GetInt32();
                        Add(row.GetProperty("target").ToString(),row.GetProperty("shader").ToString(),row.GetProperty("file").ToString(),rank==2?"recommended":rank==1?"suspect":"otherAsset",row.GetProperty("editable").GetInt32()>0,true,row.GetProperty("manualDisable").GetBoolean());
                    }break;
                case "godot":case "rpg":
                    foreach(var row in ev.GetProperty("rows").EnumerateArray()){
                        var path=row.GetProperty("path").ToString();bool edit=row.GetProperty("state").ToString()=="editable";
                        Add(row.TryGetProperty("target",out var id)?id.ToString():path,row.TryGetProperty("detail",out var detail)?detail.ToString():Path.GetFileName(path),path,edit?"recommended":"suspect",edit,ev.GetProperty("kind").GetString()=="godot");
                    }break;
                case "bakin":
                    foreach(var row in ev.GetProperty("rows").EnumerateArray()){
                        var path=row[0].ToString();bool edit=row[1].ToString()=="rpgEdit";
                        Add(path,Path.GetFileName(path),path,edit?"recommended":"suspect",edit);
                    }break;
                case "materialStrategy":{
                    var id=ev.GetProperty("target").ToString();
                    var path=ev.GetProperty("path").ToString();
                    bool writable=ev.GetProperty("writable").GetBoolean();
                    bool verified=ev.GetProperty("verified").GetBoolean();
                    bool installed=ev.GetProperty("installed").GetBoolean();
                    Add(id,Path.GetFileName(path),path,verified?"recommended":"suspect",writable);
                    catalog[id]=catalog[id] with {Strategy=ev.GetProperty("method").ToString(),Method=installed?"patched":writable?"canEdit":ev.TryGetProperty("reason",out var why)?why.ToString():"inspectOnly"};
                    break;
                }
                case "externalPak":
                    var eligible=ev.GetProperty("eligible").EnumerateArray().Select(x=>x.ToString()).ToHashSet();
                    foreach(var row in ev.GetProperty("names").EnumerateArray()){
                        var id=row.ToString();
                        catalog[id]=new(id,Path.GetFileName(id),id,"pakCandidate",eligible.Contains(id),false,eligible.Contains(id)?"cookCandidate":"inspectOnly");
                    }break;
                case "unreal":
                    var materialRules=ev.GetProperty("materialRules").EnumerateArray().Select(x=>x.ToString()).ToHashSet();
                    var scalarRules=ev.GetProperty("scalarRules").EnumerateArray().Select(x=>x.ToString()).ToHashSet();
                    var patchedMaterials=ev.GetProperty("patchedMaterials").EnumerateArray().Select(x=>x.ToString()).ToHashSet();
                    foreach(var group in ev.GetProperty("targets").EnumerateObject())
                        foreach(var path in group.Value.EnumerateArray()){
                            var id=path.ToString();
                            Add(id,Path.GetFileName(id),id,group.Name=="hints"?"suspect":"recommended",materialRules.Contains(id),group.Name=="materials");
                            if(materialRules.Contains(id)) catalog[id]=catalog[id] with {Method=scalarRules.Contains(id)?"cookedScalar":"overlayParameters"};
                            if(patchedMaterials.Contains(id)) catalog[id]=catalog[id] with {Method="patched"};
                        }
                    foreach(var mesh in ev.GetProperty("meshes").EnumerateArray()){
                        var id=mesh.GetProperty("target").ToString();
                        var method=mesh.GetProperty("state").ToString();
                        var refs=string.Join(", ",mesh.GetProperty("materials").EnumerateArray().Select(m=>m.ToString()));
                        var category=mesh.GetProperty("referenceKind").GetString()=="component" ? "componentReference" : "meshReference";
                        var triangles=mesh.GetProperty("triangles").GetInt32();
                        bool writable=method is "overlaySection" or "componentSlots";
                        bool recommended=mesh.GetProperty("recommended").GetBoolean();
                        var label=method;
                        if(recommended && writable)label=method=="overlaySection"?"recommendedSection":"recommendedSlots";
                        catalog[id]=new(id,Path.GetFileNameWithoutExtension(id),id+" → "+refs+(triangles>0?"  (△ "+triangles+")":""),recommended?"recommended":category,writable,false,label,category);
                        chosen.Remove(id);
                        if(recommended && writable)chosen.Add(id);
                    }
                    break;
                case "native":
                    foreach(var setting in ev.GetProperty("settings").EnumerateArray()){
                        var value=setting.ToString();var parts=value.Split(" | ",2);bool edit=parts.Length==2 && System.Text.RegularExpressions.Regex.IsMatch(parts[1],@"=\s*(true|1)\s*$",System.Text.RegularExpressions.RegexOptions.IgnoreCase);
                        Add(value,parts.Last(),parts.First(),edit?"recommended":"otherAsset",edit);
                    }break;
            }
        }
        FillList();
    }

    string TranslateError(string message)
    {
        foreach(string key in new[]{"oneGame","closeGame","needLoader","loaderConflict","proxy","busyGame","backupError","modified","preserved","verify","setup"})
            if(message.Contains(words[key][0],StringComparison.Ordinal)) return message.Replace(words[key][0],T(key));
        return message=="No supported native override found." ? T("noNative") : message;
    }
    void Render()
    {
        status.Text=T(state); var lines=new List<string>();
        void Add(string k,object? v)=>lines.Add(T(k)+"  ·  "+v);
        var lastRestore=events.LastOrDefault(e=>e.GetProperty("kind").GetString()=="restoreProgress");
        foreach(var ev in events) {
            string S(string k)=>ev.GetProperty(k).ToString();
            switch(S("kind")){
                case "game": Add("engine",S("engine"));Add("game",S("root"));Add("data",S("data"));lines.Add("");break;
                case "version": Add("version", S("value")=="" ? T("unknown") : S("value")); break;
                case "platforms": Add("shaderPlatforms",S("value"));break;
                case "externalPak":
                    var mount=ev.GetProperty("mount").GetString();
                    if(ev.GetProperty("iostore").GetBoolean())lines.Add(T("ioOverride"));
                    if(mount is "probeMounted" or "probeRejected" or "probePresent" or "probeInvalid")lines.Add(T(mount));
                    if(ev.GetProperty("eligible").GetArrayLength()>0 && !events.Any(v=>v.GetProperty("kind").ToString()=="materialStrategy"))lines.Add(T("replacementRequired"));
                    if(ev.GetProperty("signed").GetBoolean())lines.Add(T("signedPak"));
                    foreach(var asset in ev.GetProperty("names").EnumerateArray())Add("pakCandidate",asset.ToString());
                    if(ev.GetProperty("names").GetArrayLength()==0 && !events.Any(v=>v.GetProperty("kind").ToString()=="materialStrategy"))lines.Add(T("noManifestTarget"));
                    break;
                case "materialStrategy":
                    if(!lines.Contains(T("methodChoice")))lines.Add(T("methodChoice"));
                    if(ev.TryGetProperty("reason",out var whyUnavailable))Add(S("method"),T(whyUnavailable.ToString()));
                    break;
                case "jsonSkipped":Add("jsonSkipped",S("detail"));break;
                case "cookedExport":Add("exportCooked",S("path"));break;
                case "cookedEditor":if(ev.GetProperty("targets").GetArrayLength()>0)lines.Add(T("cookedMenu"));break;
                case "installedCooked":Add("installedCooked",S("path"));break;
                case "unreal":
                    Add("indexed",S("count"));var targets=ev.GetProperty("targets");
                    bool any=false;
                    foreach(var (key,label) in new[]{("actors","actor"),("materials","material"),("hints","nameHint")})
                        foreach(var p in targets.GetProperty(key).EnumerateArray()){Add(label,p.GetString());any=true;}
                    if(ev.TryGetProperty("incomplete",out var incomplete) && incomplete.GetBoolean())lines.Add(T("partialScan"));
                    else if(!any)lines.Add(T("none"));
                    foreach(var c in ev.GetProperty("containers").EnumerateArray()){
                        string detail=c.GetProperty("Status").ToString();
                        if(c.TryGetProperty("issue",out var issue)){
                            string code=issue.GetString()!;
                            detail=T(code)+(code=="encryptedIndex" ? "" : " ("+detail+")");
                        }else if(detail=="Read")detail=T("read");
                        else if(detail=="Read; signature not verified")detail=T("readSigned");
                        Add("containers",c.GetProperty("Name")+"  ·  "+detail);
                    }
                    break;
                case "bakin":
                    Add("bakinOuter", S("outer"));Add("bakinInner", S("inner"));
                    var entries=ev.GetProperty("rows");
                    if(entries.GetArrayLength()==0)lines.Add(T("none"));
                    foreach(var entry in entries.EnumerateArray())Add(entry[1].GetString()!,entry[0].GetString());
                    break;
                case "rpg":
                    var rpgRows=ev.GetProperty("rows");
                    if(!ev.GetProperty("supported").GetBoolean())lines.Add(T("rpgLegacy"));
                    else if(rpgRows.GetArrayLength()==0)lines.Add(T("none"));
                    foreach(var row in rpgRows.EnumerateArray()){
                        var key=row.GetProperty("state").ToString();
                        Add(key=="editable"?"rpgEdit":key=="patched"?"rpgPatched":key=="nameHint"?"nameHint":"unsupportedShader",row.GetProperty("path")+"  ·  "+row.GetProperty("detail"));
                    }break;
                case "godot":
                    Add("godotVersion",S("version"));Add("indexed",S("count"));
                    var shaders=ev.GetProperty("rows");
                    foreach(var shader in shaders.EnumerateArray())Add(shader.GetProperty("state").GetString()!, shader.GetProperty("path"));
                    if(shaders.GetArrayLength()==0)lines.Add(T("none"));
                    break;
                case "native":
                    var settings=ev.GetProperty("settings");
                    if(settings.GetArrayLength()==0)lines.Add(T("noNative"));
                    foreach(var setting in settings.EnumerateArray())lines.Add(setting.GetString()!);
                    break;
                case "unity":
                    var rows=ev.GetProperty("rows");
                    Add("containers",S("count"));Add("errors",S("errors"));Add("matches",rows.EnumerateArray().Count(row=>row.GetProperty("rank").GetInt32()>0));break;
                case "shaderResults":
                    foreach(var row in ev.GetProperty("rows").EnumerateArray())Add(row[0].ToString(),row[1].ToString());break;
                case "write": if(S("count")=="0")lines.Add(T("noWrites"));else Add("writes",S("count"));foreach(var backup in ev.GetProperty("backups").EnumerateArray())Add("siblingBackup",backup.GetString());break;
                case "restoreProgress":if(ev.Equals(lastRestore))Add("restoredBatches",S("count")+"/"+S("total"));break;
                case "dx11Shortcut":Add("launcher",S("path"));break;
                case "profile":Add("profile",S("name"));if(S("launcher")!="")Add("launcher",S("launcher"));break;
                case "mod":Add("mod",S("path"));break;
                case "retry":case "unchanged":case "restored":lines.Add(T(S("kind")));break;
                case "error":if(ev.TryGetProperty("reason",out var reason) && reason.GetString() is "shareOffline" or "pathDenied")lines.Add(T(reason.GetString()!));lines.Add(TranslateError(S("message")));if(ev.TryGetProperty("path",out var path))lines.Add(path.ToString());break;
            }
        }
        if(diagnostic.Length>0)Add("details",TranslateError(diagnostic));
        bool unreal=events.Any(e=>e.GetProperty("kind").GetString()=="game" && e.GetProperty("engine").GetString()=="Unreal");
        buildPak.Visible=catalog.Values.Any(e=>e.Category=="pakCandidate" && e.Writable);
        buildPak.Enabled=!busy && ImportTarget()!=null;
        renderer.Visible=launchGame.Visible=unreal;
        renderer.Enabled=launchGame.Enabled=!busy;
        foreach(var button in buttons.Where(b=>bindings[b] is "launch" or "dx11")) button.Enabled=!busy && unreal;
        report.Lines=lines.ToArray();
    }
    async Task Run(string action,string? package=null,string? file=null)
    {
        if(busy)return;
        if(!MayBeDirectory(game.Text.Trim().Trim('"'))){state="bad";Render();return;}
        if(action=="apply" && chosen.Count==0)return;
        string? selectionFile=null;
        busy=true;state="busy";events.Clear();diagnostic="";Render();
        foreach(var b in buttons)b.Enabled=false;game.ReadOnly=true;
        try {
            var cfg=new ProcessStartInfo("powershell.exe"){UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=home,
                RedirectStandardOutput=true,RedirectStandardError=true,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
            cfg.Environment["GAME_EFFECT_UI"]="1";
            cfg.Environment["UMR_CATALOG"]="1";
            if(action is "apply" or "exportCooked" or "replaceCooked"){
                selectionFile=Path.GetTempFileName();
                File.WriteAllText(selectionFile,JsonSerializer.Serialize(new{data=scannedData,file,targets=package!=null ? new[]{package} : chosen.Where(id=>catalog[id].Category!="pakCandidate").ToArray()}));
                cfg.Environment["UMR_SELECTION"]=selectionFile;
            }
            foreach(var arg in new[]{"-NoProfile","-ExecutionPolicy","Bypass","-File",Path.Combine(home,"RunLocal.ps1"),action,GamePath(game.Text)})cfg.ArgumentList.Add(arg);
            using var p=Process.Start(cfg)!;
            var stdout=p.StandardOutput.ReadToEndAsync();var stderr=p.StandardError.ReadToEndAsync();
            await p.WaitForExitAsync();
            var raw=await stdout;var error=await stderr;
            foreach(var line in raw.Split('\n'))if(line.StartsWith("@GET ")){
                using var doc=JsonDocument.Parse(line[5..]);events.Add(doc.RootElement.Clone());
            }
            state=p.ExitCode!=0 ? "failed" : action=="scan" && events.Any(e=>e.TryGetProperty("incomplete",out var flag) && flag.GetBoolean()) ? "partialScan" : "done";
            if(action=="apply" && p.ExitCode==0){
                var results=new List<string[]>();
                var applied=new HashSet<string>();
                foreach(var ev in events){
                    var kind=ev.GetProperty("kind").GetString();
                    if(kind=="unreal")applied.UnionWith(ev.GetProperty("materialRules").EnumerateArray().Select(x=>x.ToString()));
                    if(kind is not ("unity" or "godot"))continue;
                    foreach(var row in ev.GetProperty("rows").EnumerateArray()){
                        if(kind=="unity" && row.GetProperty("editable").GetInt32()>0)applied.Add(row.GetProperty("target").ToString());
                        if(kind=="godot" && row.GetProperty("state").ToString()=="editable")applied.Add(row.GetProperty("path").ToString());
                    }
                }
                foreach(var id in chosen)if(catalog.TryGetValue(id,out var entry) && (entry.Shader || entry.ReferenceKind!=null))
                    results.Add([applied.Contains(id)?"shaderWritten":"shaderSkipped",entry.Name+"  ·  "+entry.Path]);
                events.Add(JsonSerializer.SerializeToElement(new{kind="shaderResults",rows=results}));
            }
            if(action=="scan" && p.ExitCode==0)LoadCatalog();
            else if((p.ExitCode==0 && action is ("apply" or "restore" or "restoreAll" or "replaceCooked")) || action=="scan"){catalog.Clear();chosen.Clear();FillList();}
            if(p.ExitCode!=0 && !events.Any(e=>e.GetProperty("kind").GetString()=="error"))
                diagnostic=error.Contains("Setup.cmd")?words["setup"][0]:error.Trim();
        }
        catch(Exception e){state="failed";diagnostic=e.Message;}
        finally{if(selectionFile!=null)File.Delete(selectionFile);busy=false;foreach(var b in buttons)b.Enabled=true;game.ReadOnly=false;UpdateSelection();Render();}
    }
}

