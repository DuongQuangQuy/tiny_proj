from math import asin, cos, radians, sin, sqrt

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.addons.hr_attendance.models.hr_attendance import get_google_maps_url

_EARTH_RADIUS = 6371000  # mét


class TinyAttendanceLocation(models.Model):
    _name = 'tiny.attendance.location'
    _description = "Attendance Location"
    _order = 'name, id'

    name = fields.Char(string="Location Name", required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', string="Company", default=lambda self: self.env.company,
                                 help="Leave empty to use this location for every company.")
    latitude = fields.Float(string="Latitude", digits=(10, 7), required=True, aggregator=None)
    longitude = fields.Float(string="Longitude", digits=(10, 7), required=True, aggregator=None)
    radius = fields.Integer(string="Allowed Radius (m)", default=100, required=True, aggregator=None,
                            help="Employees can check in/out within this distance from the location.")
    max_accuracy = fields.Integer(string="Maximum GPS Error (m)", default=150, aggregator=None,
                                  help="Positions with a larger GPS error are refused, because they may be far from "
                                       "the real position. 0 to accept any error.")

    _check_radius = models.Constraint('CHECK (radius > 0)', "The allowed radius must be greater than 0.")
    _check_max_accuracy = models.Constraint('CHECK (max_accuracy >= 0)', "The maximum GPS error cannot be negative.")

    @api.constrains('latitude', 'longitude')
    def _check_coordinates(self):
        for location in self:
            if not (-90 <= location.latitude <= 90 and -180 <= location.longitude <= 180):
                raise ValidationError(_("The coordinates of %s are not valid.", location.name))
            if not location.latitude and not location.longitude:
                raise ValidationError(_("Please enter the coordinates of %s.", location.name))

    def _get_distance(self, latitude, longitude):
        """Khoảng cách đường chim bay (mét) từ vị trí tới tọa độ, công thức haversine."""
        self.ensure_one()
        lat1, lat2 = radians(self.latitude), radians(latitude)
        delta_lat = lat2 - lat1
        delta_lon = radians(longitude - self.longitude)
        a = sin(delta_lat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(delta_lon / 2) ** 2
        return 2 * _EARTH_RADIUS * asin(min(1.0, sqrt(a)))

    def action_open_map(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': get_google_maps_url(self.latitude, self.longitude),
            'target': 'new',
        }
