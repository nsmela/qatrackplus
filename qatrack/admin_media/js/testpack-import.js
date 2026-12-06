var tables = ["testlistcycles", "testlists", "tests"];
var dataTables = {};

// Strings come from Django's JavaScript catalogue (the template loads the
// admin jsi18n view). Fall back to English if it didn't load.
var gettext = window.gettext || function (s) { return s; };
var ngettext = window.ngettext || function (singular, plural, count) { return count === 1 ? singular : plural; };
var interpolate = window.interpolate || function (fmt, obj, named) {
    return named
        ? fmt.replace(/%\(\w+\)s/g, function (m) { return String(obj[m.slice(2, -2)]); })
        : fmt.replace(/%s/g, function () { return String(obj.shift()); });
};

// DataTables' own interface text (search box, paging, row counts)
var dataTablesLanguage = {
    search: gettext("Search:"),
    info: gettext("Showing _START_ to _END_ of _TOTAL_ entries"),
    infoEmpty: gettext("Showing 0 to 0 of 0 entries"),
    infoFiltered: gettext("(filtered from _MAX_ total entries)"),
    emptyTable: gettext("No data available in table"),
    zeroRecords: gettext("No matching records found"),
    paginate: {
        first: gettext("First"),
        previous: gettext("Previous"),
        next: gettext("Next"),
        last: gettext("Last")
    },
    select: {
        rows: {
            _: gettext("%d rows selected"),
            0: "",
            1: gettext("1 row selected")
        }
    },
    buttons: {
        selectAll: gettext("Select All"),
        selectNone: gettext("Select None"),
        pageLength: {
            _: gettext("Show %d Rows"),
            "-1": gettext("Show All Rows")
        }
    }
};

// A test pack is a file someone sent you, so nothing in it can be trusted.
// DataTables puts cell data into the page as HTML in two places: the cell
// itself ("display"), and the search index ("filter"), which it decodes by
// setting innerHTML on a detached element - an <img onerror> fires there too.
// So the render functions below hand DataTables escaped text for both. Escaped
// text decodes back to the same characters, so search still matches what is
// shown. Sorting and type detection never touch the page and get plain text.
// Anything else (the API's own reads, such as the keys the form posts back)
// gets the pack's value unchanged.
function escapeHtml(text){
    // & first, so the entities added after it are not escaped a second time
    return text
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

// String() first: a crafted pack can give an array or object where a string
// belongs, and DataTables would turn that into its unescaped text later.
function asText(value){
    return value === null || value === undefined ? "" : String(value);
}

// Roughly Django's striptags, which the Export Test Pack page uses: removes
// tags and comments, but leaves a "<" that does not start a tag, so
// "Dose < 2% and output > 1%" survives. It is for looks only; the text is
// still escaped afterwards, so a tag this misses is shown, never run.
function stripTags(text){
    return text.replace(/<!--[\s\S]*?-->|<\/?[a-zA-Z][^>]*>/g, "");
}

function textForType(text, type, data){
    if (type === "display" || type === "filter"){
        return escapeHtml(text);
    }
    if (type === "sort" || type === "type"){
        return text;
    }
    return data;
}

function renderText(data, type){
    return textForType(asText(data), type, data);
}

// Descriptions are HTML written by the exporting site's staff. Show them as
// the Export Test Pack page does: tags removed, what is left shown as text.
function renderDescription(data, type){
    return textForType(stripTags(asText(data)), type, data);
}

// Column 0 is the hidden object key; the description is the last column
var descriptionColumns = {testlistcycles: 2, testlists: 2, tests: 4};

function selectedSummary(all, count){
    if (all){
        return gettext("All");
    }
    return interpolate(ngettext("%(count)s Selected", "%(count)s Selected", count), {count: count}, true);
}

function setSelected(type, selected){
    var all = selected.length > 0 && dataTables[type].column(0).data().length === selected.length
    $("#"+type + "-summary").text(selectedSummary(all, selected.length));
    var val;
    if (all){
      val = "all";
    } else {
      val = JSON.stringify(selected);
    }
    $("input[name="+type+"]").attr("value", val);
}

for (var i=0; i < tables.length; i++){

    dataTables[tables[i]] = $("#"+ tables[i] + "-table").dataTable({
        buttons: [
            {extend: "selectAll", className: "button"},
            {extend: "selectNone", className: "button"},
            {
              text: gettext("Select Filtered"),
              className: "button",
              action: function () {
                $(this).DataTable().rows( {search:'applied'} ).select();
              }
            },
            {extend: "pageLength", className: "button"},
        ],
        // The first matching entry wins, so the description keeps its own renderer
        columnDefs: [
            {targets: descriptionColumns[tables[i]], render: renderDescription},
            {targets: "_all", render: renderText}
        ],
        dom: 'Bfrtip',
        language: dataTablesLanguage,
          pagingType: "full_numbers",
          select: "multi",
          initComplete: function(settings, json){
              $(this).parents(".tp-container").find(".loading").remove();
              $(".dt-button").removeClass("dt-button");
          }
      }).show().DataTable().on('select deselect', function ( e, dt, type, indexes ) {
          if (type === 'row') {
            var data = dt.rows({selected: true}).data().pluck(0).toArray();
            var type = $(dt.table().container()).attr("id").split("-")[0];
            setSelected(type, data);
          }
      }).column(0).visible(false);
}

function tpkError(msg){
  alert(msg);
}


var converters = {
  'tests': function(o){
      return [
          o.fields.name,
          o.fields.category[0],
          window.test_types[o.fields.type],
          o.fields.description
      ];
  },
  'testlists': function(o){
      return [
          o.fields.name,
          o.fields.description
      ];
  },
  'testlistcycles': function(o){
      return [
          o.fields.name,
          o.fields.description
      ];
  }
};



function loadTestPack(tpk){

  var meta = tpk.meta;
  var version = parseVersion(meta.version);

  $("#version").text(meta.version);
  $("#name").text(meta.name);
  $("#created-by").text(meta.contact);
  $("#description").text(meta.description);
  var models = ["tests", "testlists", "testlistcycles"];
  var model_map = {'tests': 'qa.test' , 'testlists': 'qa.testlist' , 'testlistcycles': 'qa.testlistcycle'};
  var objects_to_imp = {'tests': [], 'test_lists': [], 'test_list_cycles': []};
  _.each(models, function(model){
        var objects = _.map(tpk.objects[model], function(o){return JSON.parse(o);});
        var objects_to_imp = [];
        var table = dataTables[model];
        var converter = converters[model];
        _.each(objects, function(model_objects){
            table.row.add([model_objects.key].concat(converter(model_objects['object'])));
        });
        table.draw();
        $("#"+model+"-table_wrapper .buttons-select-all").click();

  });

}

$("#id_testpack").on("change", function(e){
    var files = e.target.files;
    for (var i = 0, f; f = files[i]; i++) {

      var reader = new FileReader();

      reader.onload = (function(tpkFile) {
        return function(e) {
          var data;
          $("#id_testpack_data").val(e.target.result);
          try {
            data = JSON.parse(e.target.result);
          } catch(e){
            tpkError(gettext("This file isn't a valid test pack, so nothing was loaded. Choose a test pack file exported from QATrack+ and try again."));
            return;
          }
          loadTestPack(data);
        };
      })(f);

      reader.readAsText(f);
    }
});
