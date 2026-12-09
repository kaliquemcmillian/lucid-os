import QtQuick 2.0;
import calamares.slideshow 1.0;

Presentation
{
    id: presentation
    Rectangle { anchors.fill: parent; color: "#0F0D1F"; z: -1 }
    Timer {
        interval: 12000
        running: true
        repeat: true
        onTriggered: presentation.goToNextSlide()
    }
    Slide { Rectangle { anchors.fill: parent; color: "#0F0D1F" } Image { anchors.centerIn: parent; width: 810; height: 485; fillMode: Image.PreserveAspectFit; smooth: true; source: "slide1.png" } }
    Slide { Rectangle { anchors.fill: parent; color: "#0F0D1F" } Image { anchors.centerIn: parent; width: 810; height: 485; fillMode: Image.PreserveAspectFit; smooth: true; source: "slide2.png" } }
    Slide { Rectangle { anchors.fill: parent; color: "#0F0D1F" } Image { anchors.centerIn: parent; width: 810; height: 485; fillMode: Image.PreserveAspectFit; smooth: true; source: "slide3.png" } }
    Slide { Rectangle { anchors.fill: parent; color: "#0F0D1F" } Image { anchors.centerIn: parent; width: 810; height: 485; fillMode: Image.PreserveAspectFit; smooth: true; source: "slide4.png" } }
}
